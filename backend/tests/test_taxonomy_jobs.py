"""Plan 46 — job sinh taxonomy chạy nền + tự chạy sau import.

⚠️ Marker `integration` — DB thật; KHÔNG LLM thật (`taxonomy_service.chat_structured`
bị fake theo schema). Feedback seed source "test-taxjob" + job của product
fixture tự dọn trong fixture.
"""

import json
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.core.config import get_settings
from app.db.session import SessionLocal
from app.models.feedback import Feedback
from app.models.import_ import Import
from app.models.enums import ImportStatus
from app.models.product import Product
from app.models.taxonomy import Taxonomy
from app.models.taxonomy_job import TaxonomyJob
from app.schemas.taxonomy import (
    ChildTopic,
    RootTopic,
    TaxonomyChildrenOut,
    TaxonomyRootsOut,
)
from app.services import import_service, taxonomy_jobs, taxonomy_service
from tests.conftest import SEED_EMAILS, TEST_PASSWORDS

pytestmark = pytest.mark.integration

SOURCE = "test-taxjob"


def _login(client: TestClient, account: str = "primary") -> dict[str, str]:
    resp = client.post(
        "/api/auth/token",
        data={"username": SEED_EMAILS[account], "password": TEST_PASSWORDS[account]},
    )
    assert resp.status_code == 200, resp.text
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}


def _clean(product_id) -> None:
    with SessionLocal() as db:
        db.query(TaxonomyJob).filter(TaxonomyJob.product_id == product_id).delete(
            synchronize_session=False
        )
        db.query(Import).filter(
            Import.product_id == product_id, Import.source_type == SOURCE
        ).delete(synchronize_session=False)
        db.query(Taxonomy).filter(Taxonomy.product_id == product_id).delete(
            synchronize_session=False
        )
        db.query(Feedback).filter(Feedback.source == SOURCE).delete(synchronize_session=False)
        db.commit()


@pytest.fixture()
def job_env(test_product):
    _clean(test_product.id)
    now = datetime.now(timezone.utc)
    texts = [f"thanh toán thẻ lỗi lần {i}" for i in range(4)] + [
        f"bot trả lời sai lần {i}" for i in range(4)
    ]
    with SessionLocal() as db:
        db.add_all(
            Feedback(
                product_id=test_product.id,
                source=SOURCE,
                occurred_at=now - timedelta(hours=i),
                raw_content=text,
                feedback_text=text,
            )
            for i, text in enumerate(texts)
        )
        db.commit()
    yield test_product
    _clean(test_product.id)


def _fake_chat(system, user, schema, **kwargs):
    if schema is TaxonomyRootsOut:
        return TaxonomyRootsOut(
            roots=[
                RootTopic(name="Billing", name_vi="Thanh toán", keywords=["thanh toán"]),
                RootTopic(name="AI Answers", name_vi="Câu trả lời AI", keywords=["trả lời"]),
            ]
        )
    assert schema is TaxonomyChildrenOut
    if json.loads(user)["parent"]["name"] == "Billing":
        return TaxonomyChildrenOut(
            children=[ChildTopic(name="Card Payment", name_vi="Thanh toán thẻ", evidence_ids=["e1", "e2"])]
        )
    return TaxonomyChildrenOut(
        children=[ChildTopic(name="Answer Accuracy", name_vi="Độ chính xác", evidence_ids=["e1", "e3"])]
    )


def _running_job(product_id, *, age_minutes: int = 0) -> uuid.UUID:
    with SessionLocal() as db:
        job = TaxonomyJob(
            product_id=product_id,
            trigger="manual",
            status="running",
            sample_size=30,
            created_at=datetime.now(timezone.utc) - timedelta(minutes=age_minutes),
        )
        db.add(job)
        db.commit()
        return job.id


def test_start_job_refuses_second_running_job(job_env) -> None:
    with SessionLocal() as db:
        first = taxonomy_jobs.start_job(db, job_env.id, trigger="manual")
        assert first.status == "running"
        with pytest.raises(taxonomy_jobs.TaxonomyJobBusyError) as info:
            taxonomy_jobs.start_job(db, job_env.id, trigger="import")
        assert info.value.job.id == first.id


def test_partial_unique_index_blocks_race(job_env) -> None:
    """Hai tiến trình cùng qua bước kiểm tra — DB vẫn chỉ cho một job running."""
    from sqlalchemy.exc import IntegrityError

    _running_job(job_env.id)
    with SessionLocal() as db:
        db.add(TaxonomyJob(product_id=job_env.id, trigger="import", status="running", sample_size=30))
        with pytest.raises(IntegrityError):
            db.commit()


def test_stale_running_job_is_expired_before_new_start(job_env) -> None:
    stale_id = _running_job(job_env.id, age_minutes=get_settings().TAXONOMY_JOB_STALE_MINUTES + 5)
    with SessionLocal() as db:
        job = taxonomy_jobs.start_job(db, job_env.id, trigger="manual")
        assert job.id != stale_id
        stale = db.get(TaxonomyJob, stale_id)
        assert stale.status == "failed" and "phút" in stale.error


def test_run_job_saves_nested_proposal_and_supersedes_old_draft(job_env, monkeypatch) -> None:
    monkeypatch.setattr(taxonomy_service, "chat_structured", _fake_chat)
    with SessionLocal() as db:
        old = TaxonomyJob(
            product_id=job_env.id, trigger="manual", status="completed", sample_size=30,
            proposal={"topics": [{"name": "Old"}]},
        )
        db.add(old)
        db.commit()
        old_id = old.id
        job = taxonomy_jobs.start_job(db, job_env.id, trigger="manual", sample_size=10)

    assert taxonomy_jobs.run_job(job.id) == "completed"
    with SessionLocal() as db:
        done = db.get(TaxonomyJob, job.id)
        assert done.status == "completed" and done.completed_at is not None
        pairs = [(t["name"], t["parent"]) for t in done.proposal["topics"]]
        assert pairs == [
            ("Billing", None),
            ("Card Payment", "Billing"),
            ("AI Answers", None),
            ("Answer Accuracy", "AI Answers"),
        ]
        assert done.stats["children"] == 2 and done.stats["llm_calls"] == 3
        assert db.get(TaxonomyJob, old_id).review_status == "superseded"
        # job chỉ sinh nháp — taxonomy active không đổi
        assert db.scalar(select(Taxonomy.id).where(Taxonomy.product_id == job_env.id)) is None


def test_run_job_without_feedback_fails_cleanly(seeded_users) -> None:
    with SessionLocal() as db:
        product = Product(name=f"taxjob-empty-{uuid.uuid4().hex[:8]}", owner_id=seeded_users["primary"].id)
        db.add(product)
        db.commit()
        job = taxonomy_jobs.start_job(db, product.id, trigger="manual")
        product_id = product.id
    try:
        assert taxonomy_jobs.run_job(job.id) == "failed"
        with SessionLocal() as db:
            assert "Chưa có phản hồi" in db.get(TaxonomyJob, job.id).error
    finally:
        with SessionLocal() as db:
            db.delete(db.get(Product, product_id))  # CASCADE xoá job theo
            db.commit()


def test_trigger_after_import_respects_flag_and_running_job(job_env, monkeypatch) -> None:
    ran: list = []
    monkeypatch.setattr(taxonomy_jobs, "run_job", lambda job_id: ran.append(job_id) or "completed")
    with SessionLocal() as db:
        imp = Import(product_id=job_env.id, source_type=SOURCE, status=ImportStatus.imported)
        db.add(imp)
        db.commit()
        import_id = imp.id

    monkeypatch.setattr(get_settings(), "TAXONOMY_AUTO_GENERATE_AFTER_IMPORT", False)
    assert taxonomy_jobs.trigger_after_import(job_env.id, import_id) is None

    monkeypatch.setattr(get_settings(), "TAXONOMY_AUTO_GENERATE_AFTER_IMPORT", True)
    job_id = taxonomy_jobs.trigger_after_import(job_env.id, import_id)
    assert ran == [job_id]
    with SessionLocal() as db:
        job = db.get(TaxonomyJob, job_id)
        assert job.trigger == "import" and job.import_id == import_id
    # job trên vẫn "running" (run_job bị fake) → lượt import kế tiếp không chạy trùng
    assert taxonomy_jobs.trigger_after_import(job_env.id, import_id) is None
    assert len(ran) == 1


def test_import_background_triggers_taxonomy_only_when_rows_imported(job_env, monkeypatch) -> None:
    calls: list = []
    monkeypatch.setattr(taxonomy_jobs, "trigger_after_import", lambda p, i: calls.append((p, i)))
    with SessionLocal() as db:
        imp = Import(product_id=job_env.id, source_type=SOURCE, status=ImportStatus.importing)
        db.add(imp)
        db.commit()
        import_id = imp.id

    monkeypatch.setattr(import_service, "execute_import", lambda *a, **k: {"imported": 0})
    import_service.execute_import_background(import_id, {}, {})
    assert calls == []

    monkeypatch.setattr(import_service, "execute_import", lambda *a, **k: {"imported": 8})
    import_service.execute_import_background(import_id, {}, {})
    assert calls == [(job_env.id, import_id)]

    def _boom(*a, **k):
        raise RuntimeError("import hỏng")

    monkeypatch.setattr(import_service, "execute_import", _boom)
    import_service.execute_import_background(import_id, {}, {})
    assert len(calls) == 1


def test_job_routes_start_poll_apply_dismiss(client, job_env, monkeypatch) -> None:
    monkeypatch.setattr(taxonomy_service, "chat_structured", _fake_chat)
    auth = _login(client)
    pid = str(job_env.id)

    assert client.get("/api/taxonomies/jobs/latest", params={"product_id": pid}, headers=auth).json() is None

    started = client.post("/api/taxonomies/jobs", json={"product_id": pid, "sample_size": 8}, headers=auth)
    assert started.status_code == 202, started.text
    assert started.json()["status"] == "running" and started.json()["trigger"] == "manual"

    # TestClient chạy BackgroundTasks xong trước khi trả response.
    latest = client.get("/api/taxonomies/jobs/latest", params={"product_id": pid}, headers=auth).json()
    assert latest["status"] == "completed" and latest["review_status"] is None
    assert len(latest["proposal"]["topics"]) == 4

    applied = client.post(
        "/api/taxonomies/apply",
        json={"product_id": pid, "proposal": latest["proposal"], "job_id": latest["id"]},
        headers=auth,
    )
    assert applied.status_code == 200, applied.text
    tree = client.get("/api/taxonomies", params={"product_id": pid}, headers=auth).json()["items"]
    by_name = {n["name"]: n for n in tree}
    assert by_name["Card Payment"]["parent_id"] == by_name["Billing"]["id"]
    latest = client.get("/api/taxonomies/jobs/latest", params={"product_id": pid}, headers=auth).json()
    assert latest["review_status"] == "applied"

    # đang có job chạy → 409, cả đường job lẫn đường /generate đồng bộ
    running_id = _running_job(job_env.id)
    busy = client.post("/api/taxonomies/jobs", json={"product_id": pid}, headers=auth)
    assert busy.status_code == 409
    assert busy.json()["detail"]["code"] == "taxonomy_job_running"
    assert client.post("/api/taxonomies/generate", json={"product_id": pid}, headers=auth).status_code == 409
    assert client.post(f"/api/taxonomies/jobs/{running_id}/dismiss", headers=auth).status_code == 409

    with SessionLocal() as db:
        db.get(TaxonomyJob, running_id).status = "failed"
        db.commit()
    dismissed = client.post(f"/api/taxonomies/jobs/{running_id}/dismiss", headers=auth)
    assert dismissed.status_code == 200 and dismissed.json()["review_status"] == "dismissed"

    other = _login(client, "secondary")
    assert client.get("/api/taxonomies/jobs/latest", params={"product_id": pid}, headers=other).status_code == 404
    assert client.post(f"/api/taxonomies/jobs/{running_id}/dismiss", headers=other).status_code == 404


def test_start_job_route_422_without_feedback(client, seeded_users) -> None:
    auth = _login(client)
    with SessionLocal() as db:
        product = Product(name=f"taxjob-route-{uuid.uuid4().hex[:8]}", owner_id=seeded_users["primary"].id)
        db.add(product)
        db.commit()
        product_id = product.id
    try:
        resp = client.post("/api/taxonomies/jobs", json={"product_id": str(product_id)}, headers=auth)
        assert resp.status_code == 422
        with SessionLocal() as db:
            assert db.scalar(select(TaxonomyJob.id).where(TaxonomyJob.product_id == product_id)) is None
    finally:
        with SessionLocal() as db:
            db.delete(db.get(Product, product_id))
            db.commit()
