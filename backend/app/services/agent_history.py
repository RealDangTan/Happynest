"""Lịch sử điều tra cho màn Khám phá dạng chat (plan 44).

Không thêm cột: câu hỏi của run nằm trong checkpoint LangGraph của thread
`understand-{run_id}` (đã qua Presidio trước khi vào graph — giữ ranh giới PII).
`langgraph-checkpoint-postgres` lưu giá trị nguyên thủy (str/int/float/bool)
inline trong `checkpoints.checkpoint -> 'channel_values'`, nên một truy vấn đọc
được câu hỏi cho cả trang lịch sử. Lỗi đọc (bảng chưa dựng, định dạng đổi) KHÔNG
làm hỏng endpoint: trả dict rỗng, FE rơi về tiêu đề kết luận.
"""

import logging
import uuid
from collections.abc import Iterable
from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session

logger = logging.getLogger(__name__)

UNDERSTAND_PROMPT_VERSION = "understand-v1"

_QUESTIONS_SQL = text(
    """
    SELECT DISTINCT ON (thread_id)
           thread_id,
           checkpoint -> 'channel_values' ->> 'question' AS question
    FROM checkpoints
    WHERE thread_id = ANY(:threads)
      AND checkpoint_ns = ''
      AND checkpoint -> 'channel_values' ->> 'question' IS NOT NULL
    ORDER BY thread_id, checkpoint_id DESC
    """
)


def thread_id(run_id: uuid.UUID) -> str:
    return f"understand-{run_id}"


def run_questions(db: Session, run_ids: Iterable[uuid.UUID]) -> dict[uuid.UUID, str]:
    """Câu hỏi của từng run, đọc từ checkpoint mới nhất có trường `question`."""
    by_thread = {thread_id(run_id): run_id for run_id in run_ids}
    if not by_thread:
        return {}
    try:
        # Savepoint: lỗi SQL không làm hỏng transaction của request.
        with db.begin_nested():
            rows = db.execute(_QUESTIONS_SQL, {"threads": list(by_thread)}).all()
    except Exception:  # noqa: BLE001 — lịch sử vẫn hiện được khi thiếu câu hỏi
        logger.warning("Không đọc được câu hỏi từ checkpoint LangGraph", exc_info=True)
        return {}
    questions: dict[uuid.UUID, str] = {}
    for thread, question in rows:
        run_id = by_thread.get(thread)
        if run_id is not None and question and question.strip():
            questions[run_id] = question.strip()
    return questions


def effective_status(run_status: str, latest_insight_status: str | None) -> str:
    """Trạng thái hiển thị của một run trong danh sách lịch sử.

    Run row giữ `running` cả khi graph đậu ở Gate #2; bản nháp mới nhất còn
    `pending` nghĩa là đang chờ người duyệt. Sau "điều tra thêm" bản nháp cũ
    thành `investigating` và run vẫn đang chạy.
    """
    if run_status == "running":
        return "pending_approval" if latest_insight_status == "pending" else "running"
    return run_status


def review_turn(review: Any, insight: Any) -> dict[str, Any]:
    """Một lượt duyệt: bản nháp lúc quyết định (original_value) + quyết định."""
    original = review.original_value or {}
    edited = review.edited_value or {}
    action = review.action.value if hasattr(review.action, "value") else str(review.action)
    confidence = original.get("finding_confidence")
    return {
        "insight_id": insight.id,
        "action": action,
        "reason": review.reason,
        "draft_title": original.get("title") or insight.title,
        "draft_finding": original.get("finding") or insight.finding,
        "finding_confidence": float(confidence) if isinstance(confidence, (int, float)) else None,
        "edited_title": edited.get("title"),
        "edited_finding": edited.get("finding"),
        "created_at": review.created_at,
    }
