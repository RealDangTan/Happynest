"""Job sinh đề xuất taxonomy chạy nền (plan 46).

- `start_job`: tạo job `running` — mỗi sản phẩm tối đa MỘT job đang chạy
  (kiểm tra trước + partial unique index chặn race). Job running quá
  `TAXONOMY_JOB_STALE_MINUTES` coi là treo (server chết giữa chừng) → failed.
- `run_job`: đọc dữ liệu trong một session rồi ĐÓNG session, gọi LLM 2 lượt
  (cha → con) ngoài transaction, mở session mới ghi kết quả.
- `trigger_after_import`: gọi cuối `execute_import_background` khi import
  nạp được ≥ 1 dòng — job chạy trong luồng nền của import, không chặn request.

Job CHỈ sinh bản nháp; áp dụng vẫn là cổng của người (`/api/taxonomies/apply`).
"""

import logging
import uuid
from datetime import datetime, timedelta, timezone

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.db.session import SessionLocal
from app.models.product import Product
from app.models.taxonomy_job import TaxonomyJob
from app.services import taxonomy_service

logger = logging.getLogger(__name__)

RUNNING = "running"
COMPLETED = "completed"
FAILED = "failed"
_ERROR_MAX = 500


class TaxonomyJobBusyError(Exception):
    """Sản phẩm đang có job sinh taxonomy chạy — route quy 409."""

    def __init__(self, job: TaxonomyJob | None):
        super().__init__("Sản phẩm đang có lượt sinh taxonomy chạy — đợi xong rồi thử lại.")
        self.job = job


def _now() -> datetime:
    return datetime.now(timezone.utc)


def expire_stale_jobs(db: Session, product_id: uuid.UUID) -> int:
    """Job `running` quá hạn → failed (server khởi động lại giữa lượt sinh).
    Trả số job bị đánh dấu."""
    minutes = get_settings().TAXONOMY_JOB_STALE_MINUTES
    result = db.execute(
        update(TaxonomyJob)
        .where(
            TaxonomyJob.product_id == product_id,
            TaxonomyJob.status == RUNNING,
            TaxonomyJob.created_at < _now() - timedelta(minutes=minutes),
        )
        .values(
            status=FAILED,
            completed_at=_now(),
            error=f"Lượt sinh không xong sau {minutes} phút (server có thể đã khởi động lại).",
        )
    )
    db.commit()
    return int(result.rowcount or 0)


def get_running_job(db: Session, product_id: uuid.UUID) -> TaxonomyJob | None:
    return db.scalar(
        select(TaxonomyJob).where(
            TaxonomyJob.product_id == product_id, TaxonomyJob.status == RUNNING
        )
    )


def latest_job(
    db: Session, product_id: uuid.UUID, *, import_id: uuid.UUID | None = None
) -> TaxonomyJob | None:
    expire_stale_jobs(db, product_id)
    stmt = select(TaxonomyJob).where(TaxonomyJob.product_id == product_id)
    if import_id is not None:
        stmt = stmt.where(TaxonomyJob.import_id == import_id)
    return db.scalar(stmt.order_by(TaxonomyJob.created_at.desc()).limit(1))


def start_job(
    db: Session,
    product_id: uuid.UUID,
    *,
    trigger: str,
    import_id: uuid.UUID | None = None,
    sample_size: int = 30,
    context: dict | None = None,
) -> TaxonomyJob:
    """Tạo job `running` (commit ngay). Đang có job chạy → TaxonomyJobBusyError."""
    expire_stale_jobs(db, product_id)
    running = get_running_job(db, product_id)
    if running is not None:
        raise TaxonomyJobBusyError(running)
    job = TaxonomyJob(
        id=uuid.uuid4(),
        product_id=product_id,
        import_id=import_id,
        trigger=trigger,
        status=RUNNING,
        sample_size=sample_size,
        context={k: v for k, v in (context or {}).items() if v} or None,
    )
    db.add(job)
    try:
        db.commit()
    except IntegrityError:  # race: job khác vừa chiếm partial unique index
        db.rollback()
        raise TaxonomyJobBusyError(get_running_job(db, product_id)) from None
    db.refresh(job)
    return job


def _finish(job_id: uuid.UUID, **values) -> bool:
    """Ghi kết quả — chỉ khi job còn `running` (job đã bị đánh treo thì giữ failed).
    Hoàn tất thành công → bản nháp cũ chưa duyệt của sản phẩm thành `superseded`."""
    with SessionLocal() as db:
        changed = db.execute(
            update(TaxonomyJob)
            .where(TaxonomyJob.id == job_id, TaxonomyJob.status == RUNNING)
            .values(completed_at=_now(), **values)
        ).rowcount
        if changed and values.get("status") == COMPLETED:
            product_id = db.scalar(select(TaxonomyJob.product_id).where(TaxonomyJob.id == job_id))
            db.execute(
                update(TaxonomyJob)
                .where(
                    TaxonomyJob.product_id == product_id,
                    TaxonomyJob.id != job_id,
                    TaxonomyJob.status == COMPLETED,
                    TaxonomyJob.review_status.is_(None),
                )
                .values(review_status="superseded")
            )
        db.commit()
        return bool(changed)


def run_job(job_id: uuid.UUID) -> str:
    """Chạy một job đã `start_job`. Trả status cuối. Không raise (chạy trong
    BackgroundTasks) — mọi lỗi ghi vào `taxonomy_jobs.error`."""
    with SessionLocal() as db:
        job = db.get(TaxonomyJob, job_id)
        if job is None or job.status != RUNNING:
            return job.status if job else "missing"
        product = db.get(Product, job.product_id)
        if product is None:
            _finish(job_id, status=FAILED, error="Sản phẩm không còn tồn tại.")
            return FAILED
        try:
            inp = taxonomy_service.collect_generation_input(
                db, product, sample_size=job.sample_size, context=job.context
            )
        except taxonomy_service.TaxonomyValidationError as exc:
            _finish(job_id, status=FAILED, error=str(exc)[:_ERROR_MAX])
            return FAILED
        except Exception as exc:  # noqa: BLE001
            logger.exception("taxonomy job %s: collect failed", job_id)
            _finish(job_id, status=FAILED, error=f"{type(exc).__name__}: không đọc được dữ liệu."[:_ERROR_MAX])
            return FAILED
    # Session đã đóng — không giữ connection DB trong lúc chờ provider LLM.
    try:
        proposal, stats = taxonomy_service.generate_from_input(inp)
    except Exception as exc:  # noqa: BLE001 — job nền không được nổ process
        logger.warning("taxonomy job %s failed: %s", job_id, type(exc).__name__)
        _finish(job_id, status=FAILED, error=f"{type(exc).__name__}: {exc}"[:_ERROR_MAX])
        return FAILED
    _finish(
        job_id,
        status=COMPLETED,
        proposal=proposal.model_dump(mode="json"),
        stats=stats,
    )
    logger.info(
        "taxonomy job %s: %s roots, %s children, %s llm calls",
        job_id, stats["roots"], stats["children"], stats["llm_calls"],
    )
    return COMPLETED


def trigger_after_import(product_id: uuid.UUID, import_id: uuid.UUID) -> uuid.UUID | None:
    """Import nạp xong → tự sinh đề xuất taxonomy (nếu bật cờ). Đang có job chạy
    cho sản phẩm → bỏ qua (không chạy trùng). Trả job id nếu đã chạy."""
    if not get_settings().TAXONOMY_AUTO_GENERATE_AFTER_IMPORT:
        return None
    with SessionLocal() as db:
        try:
            job = start_job(db, product_id, trigger="import", import_id=import_id)
        except TaxonomyJobBusyError:
            logger.info("taxonomy auto-run skipped: product %s already has a running job", product_id)
            return None
        job_id = job.id
    run_job(job_id)
    return job_id


def dismiss_job(db: Session, job: TaxonomyJob) -> TaxonomyJob:
    """Người bỏ bản nháp / ẩn thông báo lỗi — job không hiện lại ở FE."""
    if job.review_status is None and job.status != RUNNING:
        job.review_status = "dismissed"
        db.commit()
        db.refresh(job)
    return job


def mark_applied(db: Session, job_id: uuid.UUID, product_id: uuid.UUID) -> None:
    """Bản nháp của job đã được người áp dụng (gọi sau /apply thành công)."""
    db.execute(
        update(TaxonomyJob)
        .where(
            TaxonomyJob.id == job_id,
            TaxonomyJob.product_id == product_id,
            TaxonomyJob.status == COMPLETED,
        )
        .values(review_status="applied")
    )
    db.commit()
