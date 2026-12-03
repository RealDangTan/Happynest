"""Plan 46 — sinh taxonomy 2 lượt cha → con: phần THUẦN (không DB, không LLM).

`generate_from_input` chỉ gọi LLM qua `taxonomy_service.chat_structured` — test
thay bằng fake trả theo schema, nên chạy offline.
"""

import json
from types import SimpleNamespace

import pytest

from app.schemas.taxonomy import (
    ChildTopic,
    RootTopic,
    TaxonomyChildrenOut,
    TaxonomyRootsOut,
)
from app.services import taxonomy_service as ts


def _root(name, *, name_vi=None, keywords=(), sample_ids=()):
    return RootTopic(
        name=name,
        name_vi=name_vi,
        description=f"mô tả {name}",
        keywords=list(keywords),
        sample_ids=list(sample_ids),
    )


def _child(name, evidence_ids, name_vi=None):
    return ChildTopic(name=name, name_vi=name_vi, description=None, evidence_ids=list(evidence_ids))


def _input(samples, corpus, existing=()):
    return ts.GenerationInput(
        product={"name": "Demo", "description": None},
        context={},
        stats={"unique_texts": len(corpus)},
        samples=samples,
        corpus=corpus,
        existing=list(existing),
    )


def _row(text):
    return {"occurred_at": "2026-12-01", "source": "csv", "text": text}


def test_fold_text_strips_vietnamese_marks_and_case() -> None:
    assert ts.fold_text("  Đồng bộ   GHI CHÚ ") == "dong bo ghi chu"
    assert ts.fold_text("Thanh toán") == ts.fold_text("thanh toan")


def test_gather_evidence_uses_assigned_samples_then_ranked_keyword_hits() -> None:
    samples = [
        {"id": "s1", "text": "Thanh toán thẻ bị từ chối"},
        {"id": "s2", "text": "bot trả lời sai"},
    ]
    corpus = [
        _row("Không thanh toan được bằng ví"),  # 1 từ khoá (không dấu vẫn khớp)
        _row("Hoàn tiền chậm, thanh toán lỗi"),  # 2 từ khoá → xếp trước
        _row("bot trả lời sai"),  # không khớp
        _row("Thanh toán thẻ bị từ chối"),  # trùng mẫu đã gán → không lặp
    ]
    root = _root("Billing", name_vi="Thanh toán", keywords=["thanh toán", "hoàn tiền", "ví"], sample_ids=["s1", "s9"])
    picked = ts.gather_root_evidence(root, samples=samples, corpus=corpus, limit=10)
    assert picked[0] == "Thanh toán thẻ bị từ chối"  # mẫu lượt 1 đứng đầu
    assert picked[1] == "Hoàn tiền chậm, thanh toán lỗi"
    assert "Không thanh toan được bằng ví" in picked
    assert "bot trả lời sai" not in picked
    assert len(picked) == 3
    # "ví" < 3 ký tự sau khi bỏ dấu → bị bỏ, không khớp bừa mọi chữ "vi"
    assert ts.gather_root_evidence(
        _root("Wallet", keywords=["ví"]), samples=[], corpus=[_row("dịch vụ tệ")], limit=5
    ) == []
    # limit cắt đúng
    assert len(ts.gather_root_evidence(root, samples=samples, corpus=corpus, limit=2)) == 2


def test_sanitize_children_drops_weak_duplicate_and_parent_named() -> None:
    taken = {"billing", "account"}
    children = [
        _child("Billing", ["e1", "e2"]),  # trùng tên cha
        _child("Account", ["e1", "e2"]),  # trùng cha khác
        _child("Refund", ["e1"]),  # < 2 căn cứ
        _child("Card Payment", ["e1", "e2", "e99"]),  # e99 không tồn tại → còn 2 hợp lệ
        _child("card payment", ["e3", "e4"]),  # trùng con vừa nhận
        _child("Invoices", ["e3", "e4"], name_vi=" "),
    ]
    out = ts.sanitize_children(
        children, parent_name="Billing", evidence_ids={"e1", "e2", "e3", "e4"}, taken=taken
    )
    assert [(c.name, n) for c, n in out] == [("Card Payment", 2), ("Invoices", 2)]
    assert out[1][0].name_vi == "Invoices"  # name_vi rỗng → fallback name
    assert "card payment" in taken  # tập dùng chung được cập nhật


def test_sanitize_roots_dedupes_and_caps() -> None:
    roots = [_root("Search"), _root(" search "), *[_root(f"Area {i}") for i in range(10)]]
    out = ts.sanitize_roots(roots)
    assert len(out) == ts.MAX_ROOTS
    assert out[0].name == "Search" and out[0].name_vi == "Search"


def _fake_chat(roots, children_by_parent, calls):
    def fake(system, user, schema, **kwargs):
        payload = json.loads(user)
        calls.append((schema, payload, kwargs))
        if schema is TaxonomyRootsOut:
            return TaxonomyRootsOut(roots=roots)
        assert schema is TaxonomyChildrenOut
        result = children_by_parent[payload["parent"]["name"]]
        if isinstance(result, Exception):
            raise result
        return TaxonomyChildrenOut(children=result)

    return fake


def test_generate_from_input_builds_parent_child_tree(monkeypatch) -> None:
    samples = [
        {"id": "s1", "occurred_at": "2026-12-01", "source": "csv", "text": "sync ghi chú mất dữ liệu"},
        {"id": "s2", "occurred_at": "2026-12-01", "source": "csv", "text": "đăng nhập google lỗi"},
    ]
    corpus = [
        _row("sync ghi chú mất dữ liệu"),
        _row("đồng bộ ghi chú chậm trên điện thoại"),
        _row("sync lịch không chạy"),
        _row("đồng bộ ảnh bị trùng"),
        _row("đăng nhập google lỗi"),
    ]
    roots = [
        _root("Data Sync", name_vi="Đồng bộ dữ liệu", keywords=["sync", "đồng bộ"], sample_ids=["s1"]),
        _root("Account", name_vi="Tài khoản", keywords=["đăng nhập"], sample_ids=["s2"]),
    ]
    calls: list = []
    monkeypatch.setattr(
        ts,
        "chat_structured",
        _fake_chat(
            roots,
            {
                "Data Sync": [
                    _child("Note Sync", ["e1", "e2"], "Đồng bộ ghi chú"),
                    _child("Calendar Sync", ["e3"]),  # 1 căn cứ → bị loại
                    _child("Photo Sync", ["e3", "e4"], "Đồng bộ ảnh"),
                ]
            },
            calls,
        ),
    )
    existing = [{"name": "Data Sync", "name_vi": "Đồng bộ", "slug": "data_sync", "description": None, "parent": None}]
    proposal, stats = ts.generate_from_input(_input(samples, corpus, existing), child_sample_size=10)

    pairs = [(t.name, t.parent) for t in proposal.topics]
    assert pairs == [
        ("Data Sync", None),
        ("Note Sync", "Data Sync"),
        ("Photo Sync", "Data Sync"),
        ("Account", None),
    ]
    # Account chỉ có 1 căn cứ → không tốn call chia con
    assert stats["llm_calls"] == 2
    assert stats["skipped_roots"] == ["Account"]
    assert stats["roots"] == 2 and stats["children"] == 2
    assert stats["topic_meta"]["Data Sync"] == {"evidence_count": 4, "existing": True}
    assert stats["topic_meta"]["Note Sync"]["evidence_count"] == 2
    assert stats["prompt_version"] == ts.PROMPT_VERSION_TAXONOMY == "v6"

    roots_call, child_call = calls
    assert roots_call[0] is TaxonomyRootsOut
    assert [s["id"] for s in roots_call[1]["sample_feedback"]] == ["s1", "s2"]
    assert child_call[1]["parent"]["name"] == "Data Sync"
    assert child_call[1]["sibling_roots"] == ["Account"]
    evidence = [e["text"] for e in child_call[1]["evidence_feedback"]]
    assert evidence[0] == "sync ghi chú mất dữ liệu"  # mẫu lượt 1 đứng đầu
    assert "đăng nhập google lỗi" not in evidence
    assert all(kw["call_type"].value == "taxonomy_generate" for _, _, kw in calls)


def test_generate_from_input_survives_one_failed_child_call(monkeypatch) -> None:
    corpus = [_row(f"thanh toán lần {i}") for i in range(4)] + [_row(f"tìm kiếm lần {i}") for i in range(4)]
    roots = [
        _root("Billing", keywords=["thanh toán"]),
        _root("Search", keywords=["tìm kiếm"]),
    ]
    monkeypatch.setattr(
        ts,
        "chat_structured",
        _fake_chat(
            roots,
            {
                "Billing": RuntimeError("provider down"),
                "Search": [_child("Search Filters", ["e1", "e2"])],
            },
            [],
        ),
    )
    proposal, stats = ts.generate_from_input(_input([], corpus), child_sample_size=10)
    assert [(t.name, t.parent) for t in proposal.topics] == [
        ("Billing", None),
        ("Search", None),
        ("Search Filters", "Search"),
    ]
    assert stats["child_errors"] == {"Billing": "RuntimeError"}


def test_generate_from_input_requires_a_root(monkeypatch) -> None:
    monkeypatch.setattr(
        ts, "chat_structured", lambda *a, **k: SimpleNamespace(roots=[_root("  ")])
    )
    with pytest.raises(ts.TaxonomyValidationError):
        ts.generate_from_input(_input([], [_row("x")]))


def test_strict_schemas_cover_model_fields() -> None:
    from app.services import llm_client

    for model in (TaxonomyRootsOut, TaxonomyChildrenOut):
        assert llm_client._is_strict_schema(model)
