"""Lịch sử điều tra cho màn Khám phá dạng chat (plan 44) — unit thuần, offline."""

import uuid
from contextlib import nullcontext
from datetime import datetime, timezone
from types import SimpleNamespace

from app.models.enums import InsightReviewAction
from app.schemas.agent import AgentReviewTurnOut, AgentRunTimelineOut
from app.services import agent_history


def test_effective_status_marks_gate_two_as_pending() -> None:
    assert agent_history.effective_status("running", "pending") == "pending_approval"
    assert agent_history.effective_status("running", None) == "running"
    # Sau "điều tra thêm": bản nháp cũ investigating, graph chạy tiếp.
    assert agent_history.effective_status("running", "investigating") == "running"
    assert agent_history.effective_status("completed", "approved") == "completed"
    assert agent_history.effective_status("failed", None) == "failed"


def test_review_turn_keeps_original_draft_and_edit() -> None:
    insight = SimpleNamespace(id=uuid.uuid4(), title="Saved title", finding="Saved finding")
    review = SimpleNamespace(
        original_value={"title": "Draft title", "finding": "Draft finding", "finding_confidence": 0.7},
        edited_value={"title": "Edited title", "finding": "Edited finding"},
        action=InsightReviewAction.edit,
        reason="Rõ hơn",
        created_at=datetime(2026, 12, 3, tzinfo=timezone.utc),
    )
    turn = agent_history.review_turn(review, insight)
    out = AgentReviewTurnOut(**turn)
    assert out.action == "edit"
    assert out.draft_title == "Draft title"
    assert out.edited_title == "Edited title"
    assert out.finding_confidence == 0.7
    assert out.reason == "Rõ hơn"


def test_review_turn_falls_back_to_insight_when_original_missing() -> None:
    insight = SimpleNamespace(id=uuid.uuid4(), title="T", finding="F")
    review = SimpleNamespace(
        original_value={}, edited_value=None, action="investigate_more", reason=None,
        created_at=datetime(2026, 12, 3, tzinfo=timezone.utc),
    )
    turn = agent_history.review_turn(review, insight)
    assert (turn["draft_title"], turn["draft_finding"], turn["finding_confidence"]) == ("T", "F", None)
    assert turn["edited_title"] is None
    timeline = AgentRunTimelineOut(run_id=uuid.uuid4(), question=None, reviews=[AgentReviewTurnOut(**turn)])
    assert timeline.reviews[0].action == "investigate_more"


class _FakeResult:
    def __init__(self, rows):
        self._rows = rows

    def all(self):
        return self._rows


class _FakeSession:
    def __init__(self, rows=None, error: Exception | None = None):
        self.rows = rows or []
        self.error = error
        self.params = None

    def begin_nested(self):
        return nullcontext()

    def execute(self, _statement, params):
        self.params = params
        if self.error:
            raise self.error
        return _FakeResult(self.rows)


def test_run_questions_maps_threads_back_to_runs() -> None:
    first, second = uuid.uuid4(), uuid.uuid4()
    db = _FakeSession(rows=[(f"understand-{first}", "  Vì sao người dùng rời bỏ?  "), (f"understand-{second}", "   ")])
    questions = agent_history.run_questions(db, [first, second])
    assert questions == {first: "Vì sao người dùng rời bỏ?"}
    assert sorted(db.params["threads"]) == sorted([f"understand-{first}", f"understand-{second}"])


def test_run_questions_never_breaks_history() -> None:
    db = _FakeSession(error=RuntimeError("relation checkpoints does not exist"))
    assert agent_history.run_questions(db, [uuid.uuid4()]) == {}
    assert agent_history.run_questions(_FakeSession(), []) == {}
