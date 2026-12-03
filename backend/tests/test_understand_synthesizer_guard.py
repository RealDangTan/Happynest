"""Unit — synthesizer UNDERSTAND không được persist insight rỗng/hallucinate.

Bối cảnh 2026-10-23 (user report "chưa từng có đoạn chat nào thành công"):
DB cho thấy model yếu echo nguyên system prompt làm title với confidence 1.0
khi chưa có evidence nào — insight rác vẫn được persist vì whitelist rỗng bị
gán lại list rỗng. Guard mới: whitelist rỗng + không còn evidence khả dụng →
_limited_insight trung thực ("Không đủ bằng chứng…", confidence 0.3).
"""

import uuid

import pytest

from understand_agent import nodes as nodes_mod
from understand_agent.nodes import LLMStructureError, SharpInsight, synthesizer

_RUN_ID = str(uuid.uuid4())
_REAL_EV = str(uuid.uuid4())


def _state(**over):
    base = {
        "run_id": _RUN_ID,
        "question": "why did complaints rise?",
        "product_context": {},
        "evaluations": [],
        "evidence": [],
    }
    base.update(over)
    return base


def test_no_evidence_fabricated_ids_falls_back_to_limited_insight(monkeypatch):
    def _fake(system, user, schema, **kwargs):
        return SharpInsight(
            headline="Tổng hợp evidence-grounded insight cho người quyết định",
            answer="echo của system prompt",
            confidence=1.0,
        )

    monkeypatch.setattr(nodes_mod, "chat_structured", _fake)
    out = synthesizer(_state())
    assert out["draft_insight"]["title"].startswith("Không đủ bằng chứng")
    assert out["draft_insight"]["finding_confidence"] <= 0.5


def test_all_ids_fabricated_with_real_evidence_gets_real_ids(monkeypatch):
    def _fake(system, user, schema, **kwargs):
        return SharpInsight(
            headline="Citation complaints tập trung ở v2.17",
            answer="8/32 feedback nhắc citation lỗi ở v2.17",
            confidence=0.8,
        )

    monkeypatch.setattr(nodes_mod, "chat_structured", _fake)
    out = synthesizer(
        _state(
            evidence=[
                {
                    "evidence_id": _REAL_EV,
                    "tool": "aggregate_feedback",
                    "statement": "aggregate_feedback: {...}",
                }
            ]
        )
    )
    assert out["draft_insight"]["evidence_ids"] == [_REAL_EV]


def test_llm_structure_error_falls_back_to_limited_insight(monkeypatch):
    def _raise(*args, **kwargs):
        raise LLMStructureError("fallback chain thất bại")

    monkeypatch.setattr(nodes_mod, "chat_structured", _raise)
    out = synthesizer(_state())
    assert out["draft_insight"]["title"].startswith("Không đủ bằng chứng")


def test_synthesis_receives_result_beyond_old_truncation_limit(monkeypatch):
    import json
    captured = []
    def fake(system, user, schema, **kwargs):
        captured.append(json.loads(user))
        return SharpInsight(headline="Supported", answer="Measured", confidence=.8)
    monkeypatch.setattr(nodes_mod, "chat_structured", fake)
    synthesizer(_state(evidence=[{"evidence_id":_REAL_EV,"tool":"aggregate_feedback","statement":"x" * 500 + "12 login complaints"}]))
    assert "12 login complaints" in captured[0]["label_evidence"][0]["statement"]


def test_failed_tools_cannot_become_a_confident_finding(monkeypatch):
    monkeypatch.setattr(nodes_mod, "chat_structured", lambda *_a, **_k: pytest.fail("no usable evidence"))
    out = synthesizer(_state(evidence=[{
        "evidence_id": _REAL_EV, "tool":"representative_feedback", "statement":"{}",
        "payload":{}, "ok":False,
    }]))
    assert out["draft_insight"]["finding_confidence"] <= .5
    assert not out["draft_insight"]["evidence_ids"]


def test_samples_cannot_prove_absence_across_the_product(monkeypatch):
    monkeypatch.setattr(nodes_mod, "chat_structured", lambda *_a, **_k: SharpInsight(
        headline="Không có phản hồi về đăng nhập", answer="Không có phản hồi nào về lỗi đăng nhập trong sản phẩm.",
        confidence=1.0,
    ))
    out = synthesizer(_state(evidence=[{
        "evidence_id":_REAL_EV,"tool":"representative_feedback","statement":"One recent feedback",
        "payload":{"samples":[{"text":"One recent feedback"}]},"ok":True,
    }]))
    assert out["draft_insight"]["title"].startswith("Không đủ bằng chứng")
    assert out["draft_insight"]["finding_confidence"] <= .5


def _draft(conf=0.9):
    return SharpInsight(headline="Phàn nàn độ chính xác AI tăng", answer="Nhiều phản hồi báo AI bịa số",
                        confidence=conf)


def test_temporal_claim_without_compare_periods_is_capped_and_disclosed(monkeypatch):
    """Audit trace 2026-11-04: 'vì sao tăng' được trả lời mà không đo xu hướng."""
    monkeypatch.setattr(nodes_mod, "chat_structured", lambda *a, **k: _draft())
    out = synthesizer(_state(evidence=[
        {"evidence_id": _REAL_EV, "tool": "aggregate_feedback", "statement": "counts", "payload": {"rows": [1]}},
    ]))
    draft = out["draft_insight"]
    assert draft["finding_confidence"] <= 0.6
    assert any("compare_periods" in item for item in draft["limitations"])


def test_temporal_claim_with_compare_periods_keeps_confidence(monkeypatch):
    monkeypatch.setattr(nodes_mod, "chat_structured", lambda *a, **k: _draft())
    out = synthesizer(_state(evidence=[
        {"evidence_id": _REAL_EV, "tool": "compare_periods", "statement": "cur 30 prev 5",
         "payload": {"current": 30, "previous": 5, "change_pct": 500.0}},
    ]))
    draft = out["draft_insight"]
    assert draft["finding_confidence"] == 0.9
    assert not any("compare_periods" in item for item in draft["limitations"])


# ------------------------------------------------ plan 47: synthesizer v4

_AGG = {"evidence_id": "agg", "tool": "aggregate_feedback", "statement": "aggregate_feedback: {rows}",
        "payload": {"rows": [{"value": "billing", "count": 9}]}, "ok": True,
        "params": {"group_by": "topic", "filters": {"sentiment": "negative"}}}
_REP = {"evidence_id": "rep", "tool": "representative_feedback", "statement": "samples", "ok": True,
        "params": {"n": 30, "filters": {"sentiment": "negative"}},
        "payload": {"samples": [
            {"feedback_id": "fb-1", "source": "app", "text": "Bị trừ tiền 2 lần mà app vẫn báo chưa thanh toán, gọi tổng đài thì bắt chờ."},
            {"feedback_id": "fb-2", "source": "app", "text": "Thanh toán xong app không mở khóa gói Pro, phải đăng xuất mới thấy."},
            {"feedback_id": "fb-3", "source": "store", "text": "Bot tự gửi tin nhắn cho khách của shop lúc 2h sáng, khách chửi mình."},
        ]}}
_SEM = {"evidence_id": "sem", "tool": "semantic_search", "statement": "results", "ok": True,
        "params": {"query": "q", "k": 30, "filters": {"sentiment": "negative"}},
        "payload": {"results": [
            {"id": "fb-1", "source": "app", "snippet": "Bị trừ tiền 2 lần mà app vẫn báo chưa", "score": .9},
            {"id": "fb-4", "source": "web", "snippet": "Hết quota giữa lúc đang làm báo cáo, mất hết đoạn đang viết.", "score": .8},
        ]}}


def _sharp(**over):
    base = dict(
        headline="Thanh toán trừ tiền nhưng không mở khóa gói — người dùng mất tiền thật",
        answer="Đau nhất là tiền: trừ tiền rồi app vẫn coi như chưa trả.",
        patterns=[
            {"name": "Trừ tiền nhưng không ghi nhận thanh toán", "mechanism": "Webhook thanh toán không cập nhật quyền",
             "who_and_when": "Người nâng cấp Pro ngay sau khi trả", "pain": "Mất tiền, phải gọi tổng đài",
             "sample_count": 99,
             "quotes": [{"ref": "F01", "text": "Bị trừ tiền 2 lần mà app vẫn báo chưa thanh toán"},
                        # ref sai, câu có thật ở F02 → gán lại
                        {"ref": "F03", "text": "Thanh toán xong app không mở khóa gói Pro"},
                        # bịa → bỏ
                        {"ref": "F01", "text": "Tôi sẽ kiện công ty này ra tòa"}],
             "repro": "Mua gói Pro bằng thẻ test, kiểm tra quyền ngay sau webhook",
             "done_when": "100% giao dịch thành công mở khóa trong 5 giây"},
            {"name": "Bot tự nhắn khách lúc nửa đêm", "mechanism": "Lịch gửi không theo múi giờ",
             "pain": "Mất uy tín với khách", "sample_count": 1,
             "quotes": [{"ref": "F03", "text": "Bot tự gửi tin nhắn cho khách của shop lúc 2h sáng"}],
             "repro": "x", "done_when": "y"},
        ],
        non_obvious=["Nhãn billing chỉ bắt được một nửa ca mất tiền."],
        label_blindspot="ai_issue để trống ở phần lớn ca thanh toán",
        confidence=62,
        limitations=["Mẫu 4 phản hồi"],
    )
    base.update(over)
    return SharpInsight.model_validate(base)


def _sharp_state(**over):
    over.setdefault("evidence", [_AGG, _REP, _SEM])
    return _state(question="Điều gì khiến người dùng không hài lòng nhất?", **over)


def test_v4_payload_uses_short_refs_and_dedups(monkeypatch):
    import json
    captured = {}

    def fake(system, user, schema, **kwargs):
        captured.update(json.loads(user), _kwargs=kwargs, _schema=schema)
        return _sharp()

    monkeypatch.setattr(nodes_mod, "chat_structured", fake)
    synthesizer(_sharp_state())
    refs = [v["ref"] for v in captured["verbatims"]]
    assert refs == ["F01", "F02", "F03", "F04"]  # fb-1 đọc 2 lần → 1 ref
    assert captured["verbatims"][0]["text"].startswith("Bị trừ tiền 2 lần mà app vẫn báo chưa thanh toán")  # bản dài hơn
    assert captured["verbatims"][0]["sentiment"] == "negative"
    assert [e["evidence_id"] for e in captured["label_evidence"]] == ["agg"]
    assert "4 phản hồi gốc" in captured["sample_note"]
    assert captured["_schema"] is SharpInsight
    assert captured["_kwargs"]["prompt_version"] == "understand-v4"
    assert captured["_kwargs"]["temperature"] > 0


def test_v4_guards_quotes_patterns_and_confidence(monkeypatch):
    traces = []
    monkeypatch.setattr(nodes_mod, "chat_structured", lambda *a, **k: _sharp())
    monkeypatch.setattr(nodes_mod, "_trace", lambda state, name, output, **kw: traces.append((name, output)))
    draft = synthesizer(_sharp_state())["draft_insight"]
    ctx = draft["affected_context"]
    assert draft["finding_confidence"] == pytest.approx(0.62)  # 62 → 0–1
    # pattern chỉ 1 trích dẫn bị bỏ khi đã có pattern ≥2 trích dẫn
    assert [p["name"] for p in ctx["patterns"]] == ["Trừ tiền nhưng không ghi nhận thanh toán"]
    quotes = ctx["patterns"][0]["quotes"]
    assert [(q["ref"], q["feedback_id"]) for q in quotes] == [("F01", "fb-1"), ("F02", "fb-2")]
    assert ctx["patterns"][0]["sample_count"] == 4  # kẹp về số phản hồi đã đọc
    assert ctx["non_obvious"] and ctx["label_blindspot"]
    assert draft["impact"] == ["Trừ tiền nhưng không ghi nhận thanh toán: Mất tiền, phải gọi tổng đài"]
    assert draft["evidence_ids"] == ["agg", "rep"]  # bảng đếm + evidence của trích dẫn
    name, report = traces[-1]
    assert name == "synthesizer:guard"
    assert report["quotes_dropped"] == 1 and report["quotes_remapped"] == 1
    assert report["patterns_dropped"] == 1


def test_v4_strips_cjk_sentences(monkeypatch):
    monkeypatch.setattr(nodes_mod, "chat_structured", lambda *a, **k: _sharp(
        answer="Đau nhất là tiền. Người dùng 社交 bỏ đi. Sửa webhook trước."))
    draft = synthesizer(_sharp_state())["draft_insight"]
    assert draft["finding"] == "Đau nhất là tiền. Sửa webhook trước."


def test_v4_ungrounded_patterns_cap_confidence(monkeypatch):
    monkeypatch.setattr(nodes_mod, "chat_structured", lambda *a, **k: _sharp(
        confidence=0.9,
        patterns=[{"name": "Bịa", "mechanism": "m", "sample_count": 3,
                   "quotes": [{"ref": "F09", "text": "không hề có câu này trong dữ liệu"}]}]))
    draft = synthesizer(_sharp_state())["draft_insight"]
    assert draft["finding_confidence"] <= 0.5
    assert any("khớp nguyên văn" in x for x in draft["limitations"])
    assert draft["affected_context"]["patterns"][0]["quotes"] == []


def test_v4_review_round_verbatims_go_first(monkeypatch):
    """Trần MAX_TOTAL_VERBATIMS không được cắt mất đúng thứ người duyệt vừa đòi."""
    import json
    captured = {}
    monkeypatch.setattr(nodes_mod, "chat_structured",
                        lambda s, user, *a, **k: captured.update(json.loads(user)) or _sharp())
    follow = {**_SEM, "evidence_id": "sem2", "payload": {"results": [
        {"id": "fb-9", "source": "app", "snippet": "Ví dụ: hoàn tiền mất 3 tuần mới về tài khoản.", "score": .9}]}}
    synthesizer(_sharp_state(evidence=[_AGG, _REP, _SEM, follow], review_feedback="cho ví dụ hoàn tiền",
                             review_round_tool_start=3))
    assert captured["verbatims"][0]["text"].startswith("Ví dụ: hoàn tiền")
    assert captured["review_feedback"] == "cho ví dụ hoàn tiền"


def test_quote_matcher_rejects_trivial_and_accepts_ellipsis():
    src = "Bị trừ tiền 2 lần mà app vẫn báo chưa thanh toán, gọi tổng đài thì bắt chờ."
    assert nodes_mod._quote_matches("“Bị trừ tiền 2 lần … gọi tổng đài thì bắt chờ”", src)
    assert nodes_mod._quote_matches("bị TRỪ tiền   2 lần", src)
    assert not nodes_mod._quote_matches("tiền", src)
    assert not nodes_mod._quote_matches("Bị trừ tiền 3 lần", src)
