"""UNDERSTAND graph nodes — VoC OS §60 (plan 25 Task 2).

Safety boundaries (giữ từ graph cũ + §68):
- Planner CHỈ chọn tool từ registry; params đi qua pydantic input_model —
  tool lỗi → observation, KHÔNG CRASH graph.
- Evidence whitelist: synthesizer chỉ được trích evidence_id có thật trong
  state; không evidence → limited insight.
- Budget: đếm llm_call_logs (plan/evaluate/synthesize) TRƯỚC MỖI call LLM —
  hết ngân sách → buộc synthesize.
- Stop deterministic (planner, KHÔNG tốn plan call): hết iteration/budget,
  evaluator đủ bằng chứng 2 lần liên tiếp, hoặc planner chọn lại đúng
  tool+params bước vừa chạy → synthesize ngay.
- finding vs hypothesis tách confidence (§41); edit text qua Gate #2 được
  RE-SANITIZE trước persist.
"""

import json
import logging
import re
import uuid
from datetime import datetime, timezone
from typing import Any, Literal

from langgraph.types import interrupt
from pydantic import BaseModel, Field, ValidationError, model_validator
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.analytics import tools as analytics
from app.core.config import get_settings
from app.db.session import SessionLocal
from app.models.analysis_run import AnalysisRun
from app.models.cluster import Cluster
from app.models.evidence import Evidence
from app.models.feedback import Feedback
from app.models.enums import AiIssue, Intent, LlmCallType, RunStatus, Sentiment, Severity
from app.services import tracing
from app.services.llm_client import LLMStructureError, chat_structured
from app.services.presidio_service import sanitize
from understand_agent.state import UnderstandState

logger = logging.getLogger(__name__)

_STATEMENT_MAX = 12000
_PROMPT_STATEMENT_MAX = 6000
_MAX_CLUSTERS_CONTEXT = 5
_TOOL_NAMES = sorted(analytics.TOOLS.keys())
#: Evaluator xác nhận "đủ bằng chứng" đủ N lần liên tiếp → dừng điều tra, không
#: hỏi planner LLM nữa (chặn vòng plan→evaluate kéo dài dù evidence đã đủ).
_SUFFICIENT_ROUNDS_TO_STOP = 2


def _tool_catalog() -> list[dict[str, Any]]:
    """Catalog tool kèm signature params — sinh 1 lần từ registry (giảm chọn sai params)."""
    catalog = []
    for name in _TOOL_NAMES:
        spec = analytics.TOOLS[name]
        props = spec.input_model.model_json_schema().get("properties", {})
        params = {k: str(v.get("type", "any")) for k, v in props.items()}
        catalog.append({"tool": name, "description": spec.description, "params": params,
                        "input_schema": spec.input_model.model_json_schema()})
    return catalog


_TOOL_CATALOG = _tool_catalog()

#: Khóa `filters` mà query compiler chấp nhận NGOÀI field của product schema
#: (xem app/analytics/query_compiler.resolve_filters). Đưa vào prompt để planner
#: không đoán khóa/giá trị (audit 2026-11-04: planner lọc topic theo TÊN trong khi
#: DB lưu slug → luôn 0 dòng).
_AI_FILTERS: dict[str, list[str] | str] = {
    "topic": "slug trong product_context.taxonomy[].slug",
    "sentiment": [s.value for s in Sentiment],
    "severity": [s.value for s in Severity],
    "intent": [i.value for i in Intent],
    "ai_issue": [a.value for a in AiIssue],
    "source": "giá trị cột source (vd. App Review, Support)",
}

#: Câu hỏi/signal giả định THAY ĐỔI theo thời gian → phải có compare_periods
#: trước khi tổng hợp (audit 2026-11-04: "vì sao tăng" được trả lời từ 6 mẫu
#: feedback, không hề đo xu hướng).
_TEMPORAL_RE = re.compile(
    r"tăng|giảm|tuần này|tuần qua|tháng này|gần đây|dạo này|xu hướng|đột biến|spike|"
    r"\brise\b|\brising\b|\brose\b|increas|decreas|\bdrop|declin|\btrend|this week|"
    r"last week|recently|lately",
    re.IGNORECASE,
)


def _is_temporal(state: UnderstandState) -> bool:
    return state.get("trigger_type") == "system_signal" or bool(
        _TEMPORAL_RE.search(state.get("question") or "")
    )


#: Câu hỏi về điều người dùng CHÊ (plan 47): đếm/đọc trên phản hồi tiêu cực, không
#: phải toàn bộ (trace cffcc5e7: "41 phản hồi nhắc ai_output_quality" gồm cả lời
#: khen bị trình bày như 41 lời chê — lọc negative chỉ còn 21).
_DISSATISFACTION_RE = re.compile(
    r"không hài lòng|chưa hài lòng|bất mãn|phàn nàn|than phiền|khó chịu|bực|ghét|"
    r"\bchê\b|\btệ\b|\btồi\b|thất vọng|\blỗi\b|vấn đề|sự cố|"
    r"complain|frustrat|unhappy|dissatisf|negative|annoy|\bpain|\bissue|\bproblem|\bbug",
    re.IGNORECASE,
)

#: Tool trả phản hồi GỐC (nguyên văn) — nguồn duy nhất cho trích dẫn của synthesizer.
_VERBATIM_TOOLS = ("representative_feedback", "semantic_search")
_VERBATIM_SAMPLE = 30
_VERBATIM_MIXED_SAMPLE = 12


def _is_dissatisfaction(state: UnderstandState) -> bool:
    return bool(_DISSATISFACTION_RE.search(state.get("question") or ""))


def _base_filters(state: UnderstandState) -> dict[str, str]:
    """Filter nền của câu hỏi: câu hỏi về bất mãn → chỉ phản hồi tiêu cực."""
    return {"sentiment": Sentiment.negative.value} if _is_dissatisfaction(state) else {}


def _has_tool(state: UnderstandState, tool: str) -> bool:
    return any(e.get("tool") == tool and _usable_evidence(e) for e in state.get("evidence", []))


def _trace(state: UnderstandState, name: str, output: Any, **kwargs: Any) -> None:
    """Event non-LLM trong trace Langfuse của run (no-op khi tracing tắt)."""
    tracing.trace_event(run_id=state.get("run_id"), name=name, output=output,
                        trace_name="understand", **kwargs)


def _decide(state: UnderstandState, action: dict[str, Any], source: str) -> dict[str, Any]:
    """Trả next_action + ghi lý do lên trace: rule deterministic hay LLM (đã/không
    bị override) — đọc trace là biết vì sao agent rẽ nhánh."""
    _trace(state, "planner:decision", action,
           metadata={"source": source, "iteration": state.get("iteration", 0)})
    return {"next_action": action}


def _compact_evaluations(evaluations: list[dict[str, Any]], last_n: int) -> list[dict[str, Any]]:
    keep = ("sufficient_evidence", "contradictions", "new_questions", "data_quality_warning")
    return [{k: ev.get(k) for k in keep} for ev in evaluations[-last_n:]]


def _consecutive_sufficient(evaluations: list[dict[str, Any]]) -> int:
    """Số lần 'sufficient_evidence=True' liên tiếp tính từ cuối."""
    count = 0
    for ev in reversed(evaluations):
        if ev.get("sufficient_evidence") is True:
            count += 1
        else:
            break
    return count


def _action_sig(action: dict[str, Any] | None) -> str:
    """Chữ ký canonical (tool + params) — dùng để phát hiện bước lặp lại đúng
    bước vừa chạy (cùng tool + cùng params → kết quả sẽ giống hệt, không có
    evidence mới)."""
    if not isinstance(action, dict):
        return ""
    params = action.get("params") or {}
    spec = analytics.TOOLS.get(action.get("tool"))
    if spec is not None:
        try:
            params = spec.input_model.model_validate(params).model_dump(mode="json")
        except ValueError:
            pass
    return json.dumps(
        {"tool": action.get("tool"), "params": params},
        sort_keys=True,
        ensure_ascii=False,
    )


def _opener_action(state: UnderstandState) -> dict[str, Any]:
    """Bước ĐẦU TIÊN deterministic của mọi cuộc điều tra (chưa có evidence).

    Chính sách §69 aggregate-first, thành quy tắc cứng từ 2026-11-05 (owner duyệt):
    trace E2E cho thấy planner (qwen3) dù được dặn vẫn lọc hẹp ngay bước đầu
    (`ai_issue=inaccuracy`) → bỏ sót `hallucination`, đếm thiếu. Mở bằng aggregate
    theo topic khi có bộ chủ đề, không thì field schema đầu tiên, không nữa thì
    get_schema (0 params, luôn chạy được). Không tốn plan call."""
    context = state.get("product_context") or {}
    if context.get("taxonomy"):
        # 2026-11-05: aggregate được theo nhãn AI — chủ đề là chiều phủ toàn bộ
        # feedback đã phân loại, sát câu hỏi VoC hơn field CSV đầu tiên (e2e
        # 2026-11-03 mở bằng 'rating' coverage 0.62).
        filters = _base_filters(state)
        if filters:
            return {
                "action": "tool",
                "tool": "aggregate_feedback",
                "params": {"group_by": "topic", "filters": filters},
                "objective": (
                    "Câu hỏi về điều người dùng chê — đếm chủ đề trên phản hồi tiêu cực "
                    "(bắt buộc ở bước đầu tiên; đếm trên toàn bộ sẽ lẫn lời khen)."
                ),
            }
        return {
            "action": "tool",
            "tool": "aggregate_feedback",
            "params": {"group_by": "topic"},
            "objective": "Chưa có evidence — aggregate toàn bộ feedback theo chủ đề (bắt buộc ở bước đầu tiên).",
        }
    fields = context.get("schema_fields") or []
    first_key = next(
        (f.get("key") for f in fields if isinstance(f, dict) and f.get("key")), None
    )
    if first_key:
        return {
            "action": "tool",
            "tool": "aggregate_feedback",
            "params": {"group_by": first_key},
            "objective": (
                f"Chưa có evidence — aggregate toàn bộ feedback theo '{first_key}' "
                "(bắt buộc ở bước đầu tiên)."
            ),
        }
    return {
        "action": "tool",
        "tool": "get_schema",
        "params": {},
        "objective": "Chưa có evidence — xem schema và coverage trước (bắt buộc ở bước đầu tiên).",
    }


def _usable_evidence(item: dict) -> bool:
    if item.get("ok") is False:
        return False
    payload = item.get("payload")
    if payload is None:  # older checkpoints and statement-only evidence
        return bool(item.get("statement"))
    if not payload:
        return False
    for key in ("samples", "matches", "rows", "dimensions", "segments", "results"):
        if key in payload and not payload[key]:
            return False
    return True


def _budget_left(state: UnderstandState) -> int:
    """Số call LLM còn lại của run; DB lỗi → 0 (an toàn: không mở thêm bước)."""
    budget = state.get("llm_budget", get_settings().UNDERSTAND_LLM_BUDGET_PER_RUN)
    try:
        with SessionLocal() as db:
            return budget - _llm_budget_used(db, uuid.UUID(state["run_id"]))
    except Exception:  # noqa: BLE001 — trần iteration phải chạy được khi DB chập chờn
        logger.warning("budget check failed at max_iterations", exc_info=True)
        return 0


def _llm_budget_used(db: Session, run_id: uuid.UUID) -> int:
    from app.models.llm_call_log import LlmCallLog

    return int(
        db.scalar(
            select(func.count())
            .select_from(LlmCallLog)
            .where(
                LlmCallLog.analysis_run_id == run_id,
                LlmCallLog.call_type.in_(
                    (LlmCallType.plan, LlmCallType.evaluate, LlmCallType.synthesize)
                ),
            )
        )
        or 0
    )


# ---------------------------------------------------------------- load context


def load_context(state: UnderstandState) -> dict[str, Any]:
    """Deterministic: product + schema + coverage + taxonomy + clusters (§27)."""
    from app.services import schema_registry, taxonomy_service
    from app.services.coverage import field_coverage
    from app.models.product import Product

    product_id = uuid.UUID(state["product_id"])
    with SessionLocal() as db:
        product = db.get(Product, product_id)
        active = schema_registry.get_active_schema(db, product_id)
        context = {
            "product_name": product.name if product else "unknown",
            "schema_fields": schema_registry.schema_fields(active),
            "coverage": field_coverage(db, product_id),
            # slug = giá trị filter `topic` thật (ai_analysis.topics lưu slug);
            # name/name_vi chỉ để model hiểu nghĩa.
            "taxonomy": [
                {"slug": slug, "name": name, "name_vi": name_vi}
                for slug, name, name_vi in taxonomy_service.get_taxonomy_labels(db, product_id)
            ],
            "filter_keys": _AI_FILTERS,
            "clusters": [
                {
                    "id": str(c.id),
                    "name": c.name,
                    "feedback_count": c.feedback_count,
                    "growth_ratio": c.growth_ratio,
                    "is_emerging": c.is_emerging,
                    "is_spike": c.is_spike,
                    "suggested_priority": c.suggested_priority,
                }
                for c in db.scalars(
                    select(Cluster)
                    .where(
                        Cluster.id.in_(select(Feedback.cluster_id).where(Feedback.product_id == product_id)),
                        ~select(Feedback.id).where(
                            Feedback.cluster_id == Cluster.id,
                            Feedback.product_id != product_id,
                        ).exists(),
                    )
                    .order_by(Cluster.suggested_priority.desc().nullslast())
                    .limit(_MAX_CLUSTERS_CONTEXT)
                ).all()
            ],
        }
    _trace(
        state, "load_context",
        {"product_name": context["product_name"], "schema_fields": len(context["schema_fields"]),
         "taxonomy": len(context["taxonomy"]), "clusters": len(context["clusters"])},
        trace_update={
            "name": "understand",
            "input": {"question": state.get("question"), "trigger_type": state.get("trigger_type")},
            "metadata": {"analysis_run_id": state.get("run_id"), "product_id": state.get("product_id")},
            "tags": ["understand"],
        },
    )
    return {"product_context": context, "iteration": 0}


# -------------------------------------------------------------------- planner


ToolName = Literal[tuple(_TOOL_NAMES)]  # enum đóng từ registry


class PlannerOut(BaseModel):
    """Next step do LLM chọn — action tool (tool + params) hoặc synthesize.

    Audit trace 2026-11-04 (qwen3-30b): planner hay trả action='tool' nhưng THIẾU
    khóa `tool`, nhét tên tool vào `objective`, hoặc thiếu params bắt buộc (vd.
    inspect_cluster không cluster_id) → bước bị bỏ, run dừng sớm. Vì vậy:
    - `tool` là enum tên tool; schema Mode A khai báo MỌI khóa required;
    - validator kiểm `params` theo input_model của tool → lỗi validate đi vào
      fallback chain của chat_structured (Mode B + 1 retry KÈM thông báo lỗi cụ
      thể) để model tự sửa thay vì phí một vòng dispatch.
    """

    action: Literal["tool", "synthesize"]
    tool: ToolName | None = None  # type: ignore[valid-type]
    params: dict[str, Any] = Field(default_factory=dict)
    objective: str = Field(max_length=300)

    @model_validator(mode="after")
    def _tool_params_match(self) -> "PlannerOut":
        if self.action != "tool":
            return self
        if self.tool is None:
            raise ValueError(
                "action='tool' bắt buộc có khóa 'tool' = đúng một tên trong available_tools"
            )
        try:
            parsed = analytics.TOOLS[self.tool].input_model.model_validate(self.params or {})
        except ValidationError as exc:
            problems = "; ".join(
                f"{'.'.join(str(p) for p in err['loc']) or 'params'}: {err['msg']}"
                for err in exc.errors()
            )
            raise ValueError(
                f"params không khớp input_schema của tool '{self.tool}': {problems}"
            ) from None
        self.params = parsed.model_dump(mode="json")
        return self

    @classmethod
    def strict_json_schema(cls) -> dict[str, Any]:
        """Schema Mode A: mọi khóa required, tool = enum|null (llm_client hook)."""
        return {
            "type": "object",
            "properties": {
                "action": {"type": "string", "enum": ["tool", "synthesize"]},
                "tool": {"anyOf": [{"type": "string", "enum": list(_TOOL_NAMES)}, {"type": "null"}]},
                "params": {"type": "object"},
                "objective": {"type": "string", "maxLength": 300},
            },
            "required": ["action", "tool", "params", "objective"],
            "additionalProperties": False,
        }


def planner(state: UnderstandState) -> dict[str, Any]:
    """LLM chọn bước điều tra kế (§28). Stop conditions kiểm tra TRƯỚC khi tốn
    plan call — thoả điều kiện nào thì buộc synthesize NGAY không gọi LLM:

    - iteration >= UNDERSTAND_MAX_ITERATIONS;
    - LLM budget đã dùng hết (llm_call_logs plan+evaluate+synthesize);
    - evaluator xác nhận đủ bằng chứng `_SUFFICIENT_ROUNDS_TO_STOP` lần liên tiếp
      (chặn vòng plan→evaluate kéo dài vô nghĩa dù evidence đã đủ);
    """
    settings = get_settings()
    max_iter = settings.UNDERSTAND_MAX_ITERATIONS
    iteration = state.get("iteration", 0)

    # Iteration cap must work even if the DB is temporarily unavailable.
    if iteration >= max_iter:
        # Ngoại lệ duy nhất (plan 47): bước đọc theo yêu cầu người duyệt — mỗi vòng
        # "Điều tra thêm" 1 lần, số vòng do người bấm nên vẫn hữu hạn. Thiếu bước
        # này vòng 3 trở đi chạm trần ngay và yêu cầu của người duyệt mất hút.
        followup = _review_followup_action(state)
        if followup is not None and _budget_left(state) >= 2:
            return _decide(state, followup, "rule:review_followup")
        return _decide(state, {"action": "synthesize", "params": {},
                               "objective": f"Buộc tổng hợp: đã đạt MAX_ITERATIONS={max_iter}."},
                       "rule:max_iterations")
    with SessionLocal() as db:
        used = _llm_budget_used(db, uuid.UUID(state["run_id"]))
    budget = state.get("llm_budget", settings.UNDERSTAND_LLM_BUDGET_PER_RUN)
    evaluations = state.get("evaluations", [])[state.get("review_round_start", 0):]
    latest = evaluations[-1] if evaluations else {}

    force_reason = ""
    if iteration >= max_iter:
        force_reason = f"đã đạt MAX_ITERATIONS={max_iter}"
    elif used >= budget - 1:
        force_reason = f"đã hết LLM budget ({used}/{budget})"
    elif (state.get("evidence") and latest.get("sufficient_evidence") is True
          and not latest.get("contradictions") and not latest.get("new_questions")):
        force_reason = "đã đủ bằng chứng để trả lời câu hỏi"
    elif _consecutive_sufficient(evaluations) >= _SUFFICIENT_ROUNDS_TO_STOP:
        force_reason = (
            "evaluator xác nhận đủ bằng chứng "
            f"{_SUFFICIENT_ROUNDS_TO_STOP} lần liên tiếp"
        )
    if force_reason:
        if force_reason.startswith("đã đủ") or force_reason.startswith("evaluator"):
            # Plan 47: "đủ" sau đúng 1 bảng đếm (trace cffcc5e7) không đáng tin —
            # chưa đọc phản hồi gốc thì đọc trước, không có trích dẫn để kết luận.
            verbatim = _verbatim_action(state, budget_left=budget - used)
            if verbatim is not None:
                return _decide(state, verbatim, "rule:read_verbatims")
            # "Đủ bằng chứng" chỉ đáng tin khi đã đo xu hướng cho câu hỏi về thay
            # đổi theo thời gian — chưa đo thì đo trước (1 tool + 1 evaluate).
            temporal = _temporal_action(state, budget_left=budget - used)
            if temporal is not None:
                return _decide(state, temporal, "rule:temporal_premise")
        return _decide(state, {"action": "synthesize", "params": {},
                               "objective": f"Buộc tổng hợp: {force_reason}."},
                       "rule:stop")

    if not state.get("evidence"):
        # §69 aggregate-first là quy tắc cứng: thấy phân bố trước, LLM chọn
        # cách khoan sâu từ bước 2 (investigate_more đã có evidence → không áp).
        return _decide(state, _opener_action(state), "rule:aggregate_first")

    sample_action = {"action": "tool", "tool": "representative_feedback", "params": {},
                     "objective": "Tra cứu trước chưa có dữ liệu; đọc mẫu phản hồi thật của sản phẩm trước khi kết luận."}
    if (state.get("evidence") and not any(_usable_evidence(e) for e in state["evidence"])
            and not any(h.get("sig") == _action_sig(sample_action) for h in state.get("tool_history", []))):
        return _decide(state, sample_action, "rule:no_usable_evidence")

    # Plan 47: đọc phản hồi gốc là bước cứng ngay sau bảng đếm — trace cho thấy
    # planner LLM (qwen3) không bao giờ tự chọn đọc, câu trả lời chỉ diễn lại nhãn.
    verbatim = _verbatim_action(state, budget_left=budget - used)
    if verbatim is not None:
        return _decide(state, verbatim, "rule:read_verbatims")

    user_payload = json.dumps(
        {
            "question": state["question"],
            "review_feedback": state.get("review_feedback"),
            "trigger_type": state.get("trigger_type", "user_question"),
            "product_context": state["product_context"],
            "evidence_so_far": [
                {
                    "evidence_id": e["evidence_id"],
                    "tool": e["tool"],
                    "statement": e["statement"][:_PROMPT_STATEMENT_MAX],
                }
                for e in state.get("evidence", [])[-5:]
            ],
            "evaluations": _compact_evaluations(evaluations, 2),
            "tool_history": state.get("tool_history", [])[-5:],
            "iteration": iteration,
            "iteration_limit": max_iter,
            "available_tools": _TOOL_CATALOG,
        },
        ensure_ascii=False,
    )

    system = (
        "Bạn là điều tra viên phân tích phản hồi khách hàng. Cho câu hỏi/signal và "
        "context đã có, chọn BƯỚC TIẾP: gọi 1 tool phân tích (action='tool') hoặc "
        "tổng hợp insight khi bằng chứng đã đủ (action='synthesize'). Trả JSON đủ 4 "
        "khóa action, tool, params, objective. Khi action='tool': 'tool' PHẢI là đúng "
        "một tên trong available_tools (không ghi tên tool vào objective) và 'params' "
        "PHẢI có đủ trường bắt buộc theo input_schema của tool đó — vd. inspect_cluster "
        "cần cluster_id lấy từ product_context.clusters[].id; profile_field chỉ nhận "
        "field trong product_context.schema_fields; aggregate_feedback.group_by và "
        "segment_feedback.dimensions nhận field schema HOẶC chiều nhãn AI: sentiment, "
        "severity, intent, ai_issue, topic, source (topic là multi-label: mỗi phản hồi "
        "mang tối đa 3 chủ đề nên số đếm theo chủ đề có thể cộng quá tổng số phản hồi). "
        "Khi action='synthesize': tool=null, params={}. 'filters' chỉ dùng khóa trong "
        "product_context.filter_keys hoặc schema_fields; lọc chủ đề bằng topic=<slug>, "
        "nhiều chủ đề bằng topic='slug1,slug2' (khớp bất kỳ). "
        "Aggregate first, drill down sau (§69): khi chưa biết phân bố, aggregate theo "
        "ai_issue hoặc topic TRƯỚC rồi mới lọc; KHÔNG AND nhiều nhãn AI hẹp khi chưa "
        "thấy phân bố (vd. 'độ chính xác' gồm cả ai_issue=inaccuracy lẫn hallucination "
        "— lọc một nhãn sẽ đếm thiếu). Nếu câu hỏi/signal nói về THAY ĐỔI "
        "theo thời gian (tăng, giảm, tuần này, spike, rise…) thì PHẢI kiểm chứng bằng "
        "compare_periods (current=last_7_days, previous=previous_7_days, filters của "
        "vấn đề) trước khi synthesize. Nếu evidence_so_far RỖNG thì action PHẢI là "
        "'tool'. KHÔNG chọn lại đúng tool+params đã chạy — kết quả sẽ giống hệt. "
        "Nếu review_feedback khác null: đó là yêu cầu của người duyệt sau bản nháp "
        "trước — bước tiếp PHẢI phục vụ đúng yêu cầu đó (vd. cần ví dụ → "
        "semantic_search/representative_feedback với filters hẹp theo vấn đề họ nêu). "
        "Chỉ trả JSON."
    )
    source = "llm"
    try:
        out = chat_structured(
            system,
            user_payload,
            PlannerOut,
            call_type=LlmCallType.plan,
            prompt_version="understand-v3",
            analysis_run_id=uuid.UUID(state["run_id"]),
        )
        next_action = out.model_dump()
    except LLMStructureError:
        # LLM fail → tổng hợp từ evidence đã có (bước 1 luôn có evidence nhờ
        # aggregate_first)
        next_action = {"action": "synthesize", "params": {}, "objective": "fallback"}
        source = "fallback:llm_structure_error"

    if next_action.get("action") == "tool" and next_action.get("tool") not in _TOOL_NAMES:
        # Lưới an toàn (PlannerOut đã chặn ở validator; giữ cho output cũ/mock):
        # tool thiếu/sai tên → tổng hợp phần evidence đã có.
        return _decide(state, {
            "action": "synthesize",
            "params": {},
            "objective": (
                f"Planner chọn tool không hợp lệ "
                f"({next_action.get('tool')!r}) — tổng hợp từ evidence hiện có."
            ),
        }, f"{source}→rule:invalid_tool")

    if (
        next_action.get("action") == "tool"
        and any(_action_sig(next_action) == step.get("sig")
                for step in state.get("tool_history", []))
    ):
        # Planner chọn lại đúng bước vừa chạy — sẽ không có thông tin mới;
        # tổng hợp luôn thay vì quét thêm vòng plan→evaluate.
        return _decide(state, {
            "action": "synthesize",
            "params": {},
            "objective": "Bước kế trùng đúng bước vừa chạy — tổng hợp từ evidence hiện có.",
        }, f"{source}→rule:repeat")

    if next_action.get("action") == "synthesize":
        temporal = _temporal_action(state, budget_left=budget - used - 1)
        if temporal is not None:
            return _decide(state, temporal, f"{source}→rule:temporal_premise")
    return _decide(state, next_action, source)


def _temporal_action(state: UnderstandState, *, budget_left: int) -> dict[str, Any] | None:
    """compare_periods 7 ngày cho câu hỏi giả định xu hướng nếu CHƯA đo lần nào.

    Lọc theo `filters` của bước tool gần nhất (thường là vấn đề đang điều tra);
    chạy tối đa 1 lần (đã có trong tool_history → None) và chỉ khi còn ≥2 call
    budget cho evaluate + synthesize."""
    if not _is_temporal(state) or budget_left < 2:
        return None
    if any(h.get("tool") == "compare_periods" for h in state.get("tool_history", [])):
        return None
    return {
        "action": "tool",
        "tool": "compare_periods",
        "params": {"filters": _last_filters(state), "current": "last_7_days", "previous": "previous_7_days"},
        "objective": "Câu hỏi giả định thay đổi theo thời gian — kiểm chứng xu hướng 7 ngày trước khi kết luận.",
    }


def _step_params(step: dict[str, Any]) -> dict[str, Any]:
    try:
        params = json.loads(step.get("sig") or "{}").get("params") or {}
    except ValueError:
        return {}
    return params if isinstance(params, dict) else {}


def _last_filters(state: UnderstandState) -> dict[str, Any]:
    """`filters` của bước tool chạy được gần nhất (thường là vấn đề đang điều tra)."""
    for step in reversed(state.get("tool_history", [])):
        params = _step_params(step)
        if step.get("ok") and isinstance(params.get("filters"), dict):
            return params["filters"]
    return {}


def _review_followup_action(state: UnderstandState) -> dict[str, Any] | None:
    """Vòng "Điều tra thêm": semantic_search theo câu hỏi + yêu cầu người duyệt,
    đúng 1 lần mỗi vòng (trace cffcc5e7: "ví dụ ra" bị bỏ qua 2 lần liền)."""
    feedback = (state.get("review_feedback") or "").strip()
    if not feedback or not state.get("evidence"):
        return None
    round_steps = state.get("tool_history", [])[state.get("review_round_tool_start", 0):]
    if any(h.get("tool") == "semantic_search" for h in round_steps):
        return None
    question = (state.get("question") or "").strip()
    return {
        "action": "tool",
        "tool": "semantic_search",
        "params": {"query": f"{question}\n{feedback}"[:1000], "k": _VERBATIM_SAMPLE,
                   "filters": _base_filters(state)},
        "objective": "Người duyệt yêu cầu điều tra thêm — tìm phản hồi gốc sát đúng yêu cầu đó.",
    }


def _verbatim_action(state: UnderstandState, *, budget_left: int) -> dict[str, Any] | None:
    """Bước đọc phản hồi GỐC kế tiếp còn thiếu (plan 47), None = đã đọc đủ.

    Thứ tự: vòng "Điều tra thêm" → semantic_search theo yêu cầu người duyệt (1 lần
    mỗi vòng); vòng đầu → representative_feedback(n=30) → semantic_search(câu hỏi,
    k=30) → câu hỏi về bất mãn thêm 12 mẫu sentiment=mixed (lời chê lẫn trong lời
    khen thường là chỗ đau tinh tế nhất). Tính "đã đọc" theo TÊN tool trong
    tool_history — kể cả bước lỗi, để không lặp vô hạn. Cần ≥2 call budget cho
    evaluate + synthesize."""
    if not state.get("evidence") or budget_left < 2:
        return None
    followup = _review_followup_action(state)
    if followup is not None:
        return followup
    history = state.get("tool_history", [])
    base = _base_filters(state)
    question = (state.get("question") or "").strip()
    tried = {h.get("tool") for h in history}
    if "representative_feedback" not in tried:
        return {
            "action": "tool",
            "tool": "representative_feedback",
            "params": {"n": _VERBATIM_SAMPLE, "filters": base},
            "objective": "Đọc phản hồi gốc (mẫu đa nguồn) trước khi kết luận — số đếm nhãn không cho biết hỏng ở đâu.",
        }
    if "semantic_search" not in tried and question:
        return {
            "action": "tool",
            "tool": "semantic_search",
            "params": {"query": question[:1000], "k": _VERBATIM_SAMPLE, "filters": base},
            "objective": "Tìm phản hồi gốc sát câu hỏi nhất để trích dẫn.",
        }
    mixed = {"sentiment": Sentiment.mixed.value}
    read_any = any(e.get("tool") in _VERBATIM_TOOLS and _usable_evidence(e)
                   for e in state.get("evidence", []))
    if base and read_any and not any(
        h.get("tool") == "representative_feedback" and _step_params(h).get("filters") == mixed
        for h in history
    ):
        return {
            "action": "tool",
            "tool": "representative_feedback",
            "params": {"n": _VERBATIM_MIXED_SAMPLE, "filters": mixed},
            "objective": "Đọc thêm phản hồi vừa khen vừa chê — lời chê lẫn trong lời khen hay là chỗ đau tinh tế.",
        }
    return None


# ------------------------------------------------------------------- dispatch


def dispatch(state: UnderstandState) -> dict[str, Any]:
    """Chạy tool từ registry + GHI evidence row (§38). Tool lỗi → observation."""
    action = state["next_action"] or {}
    tool_name = action.get("tool")
    run_id = uuid.UUID(state["run_id"])
    product_id = uuid.UUID(state["product_id"])

    with tracing.trace_span(
        run_id=state.get("run_id"), name=f"tool:{tool_name or 'unknown'}",
        input={"params": action.get("params", {}), "objective": action.get("objective")},
        metadata={"iteration": state.get("iteration", 0)},
        trace_name="understand",
    ) as span:
        if tool_name not in analytics.TOOLS:
            observation = {"error": f"tool '{tool_name}' không tồn tại."}
            result: dict[str, Any] = {}
        else:
            spec = analytics.TOOLS[tool_name]
            try:
                with SessionLocal() as tool_db:
                    result = spec(tool_db, product_id, action.get("params", {}))
                observation = {"ok": True}
            except Exception as exc:  # noqa: BLE001 — tool fail không được crash graph
                logger.warning("tool %s fail: %s", tool_name, type(exc).__name__)
                result = {}
                observation = {"error": f"{type(exc).__name__}: {exc}"[:300]}
        if span is not None:
            # result = aggregate/snippet ĐÃ sanitize (feedback_text qua biên ingest)
            span.update(
                output={"observation": observation, "result": result},
                level="ERROR" if "error" in observation else "DEFAULT",
                status_message=observation.get("error"),
            )

    # source_tool là NOT NULL — tool thiếu tên/sai (planner lỗi) vẫn phải ghi
    # được evidence để graph không crash; observation đã mang lỗi cho planner.
    safe_tool = tool_name if tool_name in analytics.TOOLS else (tool_name or "unknown")
    statement = json.dumps(result, ensure_ascii=False)[:_STATEMENT_MAX] or "no data"
    with SessionLocal() as db:
        evidence = Evidence(
            run_id=run_id,
            product_id=product_id,
            type="tool_result",
            statement=f"{safe_tool}: {statement}"[:_STATEMENT_MAX],
            payload={"tool": tool_name, "result": result, "observation": observation},
            coverage=result.get("coverage"),
            source_tool=safe_tool,
        )
        db.add(evidence)
        db.commit()
        evidence_id = str(evidence.id)

    return {
        "evidence": [
            {
                "evidence_id": evidence_id,
                "tool": safe_tool,
                "statement": f"{safe_tool}: {statement}",
                "payload": result,
                "ok": "ok" in observation,
                # filters của bước đọc — synthesizer biết mẫu là tiêu cực/mixed (plan 47)
                "params": action.get("params") or {},
            }
        ],
        "tool_history": [
            {
                "tool": tool_name or "unknown",
                "ok": "ok" in observation,
                "error": observation.get("error"),
                "sig": _action_sig(action),
            }
        ],
    }


# ------------------------------------------------------------------ evaluator


class Support(BaseModel):
    """Một giả thuyết được evidence hỗ trợ — trích id, KHÔNG chép nội dung evidence
    (audit 2026-11-04: evaluator chép nguyên statement → 434 token, 16 s/call)."""

    hypothesis: str = Field(default="", max_length=400)
    strength: Literal["weak", "moderate", "strong"] = "weak"
    evidence_ids: list[str] = Field(default_factory=list)


class EvaluateOut(BaseModel):
    supports: list[Support] = Field(default_factory=list)
    contradictions: list[str] = Field(default_factory=list)
    new_questions: list[str] = Field(default_factory=list)
    data_quality_warning: str | None = None
    sufficient_evidence: bool

    @classmethod
    def strict_json_schema(cls) -> dict[str, Any]:
        """Schema inline (không $ref — provider OpenRouter không đều tay với $defs)."""
        return {
            "type": "object",
            "properties": {
                "supports": {"type": "array", "items": {
                    "type": "object",
                    "properties": {
                        "hypothesis": {"type": "string"},
                        "strength": {"type": "string", "enum": ["weak", "moderate", "strong"]},
                        "evidence_ids": {"type": "array", "items": {"type": "string"}},
                    },
                    "required": ["hypothesis", "strength", "evidence_ids"],
                    "additionalProperties": False,
                }},
                "contradictions": {"type": "array", "items": {"type": "string"}},
                "new_questions": {"type": "array", "items": {"type": "string"}},
                "data_quality_warning": {"anyOf": [{"type": "string"}, {"type": "null"}]},
                "sufficient_evidence": {"type": "boolean"},
            },
            "required": ["supports", "contradictions", "new_questions",
                         "data_quality_warning", "sufficient_evidence"],
            "additionalProperties": False,
        }


def evaluator(state: UnderstandState) -> dict[str, Any]:
    """LLM đánh giá evidence mới nhất (§39) — lưu vào state.evaluations."""
    latest = (state.get("evidence") or [{}])[-1]
    if not _usable_evidence(latest):
        _trace(state, "evaluator:skip", {"reason": "latest evidence unusable", "tool": latest.get("tool")})
        return {"evaluations": [{"sufficient_evidence": False,
                                 "data_quality_warning": "Bước tra cứu chưa có dữ liệu khả dụng; không suy ra rằng sản phẩm không có vấn đề."}],
                "iteration": state.get("iteration", 0) + 1}
    user_payload = json.dumps(
        {
            "question": state["question"],
            "review_feedback": state.get("review_feedback"),
            "temporal_question": _is_temporal(state),
            "has_verbatims": any(e.get("tool") in _VERBATIM_TOOLS and _usable_evidence(e)
                                 for e in state.get("evidence", [])),
            "latest_evidence": {
                "evidence_id": latest.get("evidence_id"),
                "tool": latest.get("tool"),
                "statement": latest.get("statement", "")[:_PROMPT_STATEMENT_MAX],
            },
            "all_evidence": [
                {"evidence_id": e.get("evidence_id"), "tool": e.get("tool"),
                 "statement": e["statement"][:150]}
                for e in state.get("evidence", [])
            ],
        },
        ensure_ascii=False,
    )
    with SessionLocal() as db:
        used = _llm_budget_used(db, uuid.UUID(state["run_id"]))
    if used >= state.get("llm_budget", get_settings().UNDERSTAND_LLM_BUDGET_PER_RUN) - 1:
        _trace(state, "evaluator:skip", {"reason": "llm budget", "used": used})
        return {"evaluations": [{"sufficient_evidence": False}],
                "iteration": state.get("iteration", 0) + 1}
    try:
        out = chat_structured(
            "Bạn là điều tra viên khách quan. Đánh giá evidence mới nhất: có hỗ trợ "
            "giả thuyết nào (supports[].evidence_ids CHỈ dùng evidence_id đã cho, KHÔNG "
            "chép lại nội dung evidence), mâu thuẫn gì, câu hỏi mới nào nảy sinh, dữ liệu "
            "có vấn đề chất lượng không, và bằng chứng đã ĐỦ để trả lời câu hỏi chưa "
            "(§39). Nếu temporal_question=true mà chưa có evidence compare_periods thì "
            "sufficient_evidence=false (chưa đo xu hướng). Mẫu phản hồi/semantic_search "
            "một mình không đủ để kết luận tần suất. Nếu has_verbatims=false thì "
            "sufficient_evidence=false: số đếm nhãn không cho biết sản phẩm hỏng ở đâu, "
            "cần đọc phản hồi gốc. Nếu review_feedback khác null thì đó là yêu cầu của "
            "người duyệt cho vòng này — chỉ sufficient_evidence=true khi evidence đã đáp "
            "ứng đúng yêu cầu đó. Chỉ trả JSON.",
            user_payload,
            EvaluateOut,
            call_type=LlmCallType.evaluate,
            prompt_version="understand-v3",
            analysis_run_id=uuid.UUID(state["run_id"]),
        )
        evaluation = out.model_dump()
    except LLMStructureError:
        evaluation = {"sufficient_evidence": False, "supports": [], "contradictions": [], "new_questions": []}
    return {
        "evaluations": [evaluation],
        "iteration": state.get("iteration", 0) + 1,
    }


# ---------------------------------------------------------------- synthesizer


class InsightDraft(BaseModel):
    """Hình dạng draft lưu vào insight (Gate #2 + persist). Từ plan 47 LLM trả
    `SharpInsight`; server map sang dict cùng khóa này."""

    title: str = Field(max_length=255)
    finding: str = Field(max_length=2000)
    finding_confidence: float = Field(ge=0.0, le=1.0)
    hypothesis_statement: str | None = Field(default=None, max_length=1000)
    hypothesis_confidence: float | None = Field(default=None, ge=0.0, le=1.0)
    affected_context: dict[str, Any] = Field(default_factory=dict)
    impact: list[str] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)
    evidence_ids: list[str] = Field(min_length=1)


# ------------------------------------------------------- synthesizer v4 (plan 47)

_SYNTH_PROMPT_VERSION = "understand-v4"

#: Prompt "trung tính" của thí nghiệm plan 47 (không mớm gì về sản phẩm/persona):
#: deepseek-v4.1-flash trích dẫn khớp 18/18, gọi được cơ chế hỏng thay vì tên nhãn.
_SYNTH_SYSTEM = """Bạn là một user researcher lão luyện: đọc vài chục phản hồi thật của người dùng và chỉ ra được thứ cả team chưa ai nhìn thấy. Người đọc kết quả là PM và kỹ sư sẽ phải SỬA điều bạn chỉ ra trong tuần tới, nên câu nào chung chung là câu vô dụng.

Cách làm:
1. Đọc từng verbatim như tin nhắn của một người thật. Bắt được mỉa mai (khen ngoài miệng nhưng thực ra chê), nhận ra người viết là ai (vai trò, bối cảnh sử dụng của họ) và họ đang cố làm việc gì thì hỏng.
2. Gom theo CƠ CHẾ HỎNG (bot/app làm sai cái gì, trong tình huống nào, gây hậu quả gì), KHÔNG gom theo nhãn. "Chất lượng AI kém", "độ chính xác thấp", "hiệu suất chưa tốt" là tên nhãn, không phải phát hiện. Một phát hiện có hình dạng như: "app báo thức tự tắt chuông khi máy vào chế độ tiết kiệm pin, nên người dậy sớm đi ca bị trễ làm". Câu hỏi không phải về lời chê thì vẫn gom theo cơ chế cụ thể (họ làm gì, sản phẩm phản ứng ra sao, kết quả thế nào) và trả lời đúng câu hỏi.
3. Xếp hạng theo mức đau thật (mất tiền, mất công sức, mất uy tín với người khác, bị chặn hoàn toàn) nhân tần suất trong mẫu, không chỉ theo số đếm nhãn. Nói rõ vì sao xếp như vậy.
4. Tìm ít nhất một điều KHÔNG hiển nhiên: mâu thuẫn với số đếm nhãn, một nhóm người dùng bị đau hơn hẳn, hai lời phàn nàn tưởng khác nhau nhưng chung một gốc, hoặc chỗ bộ nhãn tự động đang che mất vấn đề.
5. Mỗi pattern trích ít nhất 2 verbatim bằng ref (F01...), chép NGUYÊN VĂN đoạn liên quan; chỉ dùng ref có trong dữ liệu.
6. Mỗi pattern có một ca tái hiện cụ thể mà kỹ sư làm theo được, và tiêu chí "đã sửa xong" kiểm được.

Nếu review_feedback khác null: người duyệt đã đọc bản nháp trước và yêu cầu đúng điều đó — headline và answer phải đáp ứng trực tiếp yêu cầu ấy (vd. họ đòi ví dụ thì dẫn ví dụ cụ thể).

Giọng văn: tiếng Việt tự nhiên như đang nói với đồng nghiệp trong buổi họp: câu ngắn, có chính kiến, gọi đúng tên sự việc. Không dùng văn mẫu kiểu "nhìn chung", "tổng quan", "cải thiện trải nghiệm người dùng", "nâng cao chất lượng", "đáng chú ý là". Phép thử cho từng câu: nếu một người CHƯA đọc dữ liệu cũng đoán ra được câu đó thì viết lại.

Trung thực: đây là mẫu, số đếm trong mẫu chỉ là cỡ gợi ý, không phải tỉ lệ toàn sản phẩm; nhãn tự động phủ thấp thì nói thẳng. Không bịa số, không bịa trích dẫn. Không khẳng định tăng/giảm/xu hướng nếu label_evidence không có compare_periods. Chủ đề (topic) là đa nhãn: số đếm theo chủ đề không cộng dồn thành tổng.
Viết thuần tiếng Việt (giữ nguyên thuật ngữ kỹ thuật tiếng Anh khi cần), không chèn chữ Hán hay nửa câu tiếng Anh. headline: một câu nói thẳng phát hiện chính. answer: 4–8 câu. patterns: 3–6 cơ chế, xếp theo hạng từ đau nhất; sample_count = số phản hồi TRONG MẪU khớp cơ chế đó. confidence là số 0–1.
Chỉ trả JSON khớp schema."""


def _sobj(props: dict[str, Any]) -> dict[str, Any]:
    return {"type": "object", "additionalProperties": False, "properties": props,
            "required": list(props)}


_STR = {"type": "string"}
_SHARP_SCHEMA = _sobj({
    "headline": _STR,
    "answer": _STR,
    "patterns": {"type": "array", "items": _sobj({
        "name": _STR,
        "mechanism": _STR,
        "who_and_when": _STR,
        "pain": _STR,
        "sample_count": {"type": "integer"},
        "quotes": {"type": "array", "items": _sobj({"ref": _STR, "text": _STR})},
        "repro": _STR,
        "done_when": _STR,
    })},
    "non_obvious": {"type": "array", "items": _STR},
    "label_blindspot": _STR,
    "confidence": {"type": "number"},
    "limitations": {"type": "array", "items": _STR},
})


class QuoteOut(BaseModel):
    ref: str = ""
    text: str = ""


class PatternOut(BaseModel):
    name: str
    mechanism: str = ""
    who_and_when: str = ""
    pain: str = ""
    sample_count: int = 0
    quotes: list[QuoteOut] = Field(default_factory=list)
    repro: str = ""
    done_when: str = ""


class SharpInsight(BaseModel):
    """Đầu ra synthesizer v4 — server kiểm trích dẫn rồi map sang InsightDraft.

    Không đặt max_length/khoảng giá trị ở đây: vượt một chút không đáng làm hỏng
    cả lượt tổng hợp; guard server cắt/kẹp sau (glm-5.3 từng trả confidence=62)."""

    headline: str = Field(min_length=1)
    answer: str = Field(min_length=1)
    patterns: list[PatternOut] = Field(default_factory=list)
    non_obvious: list[str] = Field(default_factory=list)
    label_blindspot: str = ""
    confidence: float = 0.5
    limitations: list[str] = Field(default_factory=list)

    @classmethod
    def strict_json_schema(cls) -> dict[str, Any]:
        return _SHARP_SCHEMA


#: Chữ Hán/Kana/Hangul — model rẻ (glm-5.3-flash) từng chèn "社交" giữa câu Việt.
_CJK_RE = re.compile(r"[぀-ヿ㐀-䶿一-鿿豈-﫿가-힯]")
_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?;])\s+")
_ELLIPSIS_RE = re.compile(r"\.{3,}|…")
_QUOTE_CHARS = "\"'“”‘’«»「」 .,;:"
_MIN_QUOTE_CHARS = 12


def _norm_text(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip().casefold()


def _quote_matches(quote: str, verbatim: str) -> bool:
    """Trích dẫn khớp nguyên văn: mọi đoạn (tách bởi "…") là chuỗi con của verbatim
    và tổng độ dài đủ nghĩa (chặn kiểu trích "lỗi" khớp mọi phản hồi)."""
    source = _norm_text(verbatim)
    parts = [p.strip(_QUOTE_CHARS) for p in _ELLIPSIS_RE.split(_norm_text(quote))]
    parts = [p for p in parts if p]
    if not parts or not source:
        return False
    if sum(len(p) for p in parts) < min(_MIN_QUOTE_CHARS, len(source)):
        return False
    return all(p in source for p in parts)


def _strip_cjk(text: str, counter: list[int]) -> str:
    """Bỏ câu có chữ CJK (plan 47 định gọi lại 1 lần — đổi sang lọc để không tốn
    thêm call/độ trễ); câu duy nhất thì chỉ xóa ký tự."""
    if not text or not _CJK_RE.search(text):
        return text
    sentences = _SENTENCE_SPLIT_RE.split(text)
    kept = [s for s in sentences if not _CJK_RE.search(s)]
    counter[0] += len(sentences) - len(kept)
    out = " ".join(kept).strip()
    return out or re.sub(r"\s{2,}", " ", _CJK_RE.sub("", text)).strip()


def _clip(text: str, limit: int) -> str:
    """Cắt ở ranh giới câu gần nhất (không cắt giữa chữ) khi vượt cột DB."""
    text = (text or "").strip()
    if len(text) <= limit:
        return text
    cut = text[: limit - 1]
    end = max(cut.rfind(". "), cut.rfind("! "), cut.rfind("? "))
    return cut[: end + 1] if end > limit * 0.6 else cut.rstrip() + "…"


def _verbatim_refs(state: UnderstandState) -> list[dict[str, Any]]:
    """Phản hồi gốc đã đọc → danh sách ref ngắn F01… (dedup theo feedback_id).

    Vòng "Điều tra thêm" đặt phản hồi của vòng hiện tại LÊN ĐẦU để trần
    MAX_TOTAL_VERBATIMS không cắt mất đúng thứ người duyệt vừa yêu cầu."""
    evidence = state.get("evidence", [])
    start = state.get("review_round_tool_start", 0) if state.get("review_feedback") else 0
    ordered = evidence[start:] + evidence[:start]
    cap = get_settings().MAX_TOTAL_VERBATIMS
    items: list[dict[str, Any]] = []
    by_id: dict[str, dict[str, Any]] = {}
    for ev in ordered:
        if ev.get("tool") not in _VERBATIM_TOOLS or not _usable_evidence(ev):
            continue
        payload = ev.get("payload") or {}
        filters = (ev.get("params") or {}).get("filters") or {}
        for row in payload.get("samples") or payload.get("results") or []:
            if not isinstance(row, dict):
                continue
            fid = str(row.get("feedback_id") or row.get("id") or "")
            text = str(row.get("text") or row.get("snippet") or "").strip()
            if not fid or not text:
                continue
            if fid in by_id:
                if len(text) > len(by_id[fid]["text"]):  # representative 300 > semantic 200 ký tự
                    by_id[fid]["text"] = text
                continue
            if len(items) >= cap:
                continue
            item = {"ref": f"F{len(items) + 1:02d}", "feedback_id": fid,
                    "evidence_id": ev.get("evidence_id"), "source": row.get("source"),
                    "sentiment": filters.get("sentiment"), "text": text}
            by_id[fid] = item
            items.append(item)
    return items


def _sample_note(verbatims: list[dict[str, Any]], label_evidence: list[dict[str, Any]]) -> str:
    if not verbatims:
        return ("Không đọc được phản hồi gốc nào — chỉ có số đếm nhãn; nói thẳng giới hạn này, "
                "không bịa trích dẫn.")
    groups: dict[str, int] = {}
    for v in verbatims:
        key = f"sentiment={v['sentiment']}" if v.get("sentiment") else "không lọc sentiment"
        groups[key] = groups.get(key, 0) + 1
    parts = ", ".join(f"{n} ({k})" for k, n in groups.items())
    return (f"Đã đọc {len(verbatims)} phản hồi gốc: {parts}. Mỗi phản hồi cắt tối đa 300 ký tự. "
            f"Có {len(label_evidence)} bảng số đếm/nhãn tự động kèm theo (label_evidence).")


def _apply_sharp_guards(
    out: SharpInsight, verbatims: list[dict[str, Any]], report: dict[str, Any]
) -> dict[str, Any]:
    """Kiểm trích dẫn, lọc pattern, kẹp số — trả phần nội dung của draft."""
    refs = {v["ref"]: v for v in verbatims}
    cjk = [0]
    patterns: list[dict[str, Any]] = []
    for pat in out.patterns:
        quotes: list[dict[str, Any]] = []
        seen_refs: set[str] = set()
        for q in pat.quotes:
            report["quotes_total"] += 1
            ref = (q.ref or "").strip().upper()
            target = refs.get(ref)
            if target is None or not _quote_matches(q.text, target["text"]):
                # Ref sai nhưng câu có thật ở phản hồi khác → gán lại đúng ref.
                target = next((v for v in verbatims if _quote_matches(q.text, v["text"])), None)
                if target is None:
                    report["quotes_dropped"] += 1
                    continue
                report["quotes_remapped"] += 1
            if target["ref"] in seen_refs:
                continue
            seen_refs.add(target["ref"])
            quotes.append({"ref": target["ref"], "feedback_id": target["feedback_id"],
                           "source": target.get("source"), "text": _clip(q.text, 400)})
        patterns.append({
            "name": _clip(_strip_cjk(pat.name, cjk), 200),
            "mechanism": _clip(_strip_cjk(pat.mechanism, cjk), 1500),
            "who_and_when": _clip(_strip_cjk(pat.who_and_when, cjk), 800),
            "pain": _clip(_strip_cjk(pat.pain, cjk), 800),
            "sample_count": pat.sample_count,
            "quotes": quotes,
            "repro": _clip(_strip_cjk(pat.repro, cjk), 1500),
            "done_when": _clip(_strip_cjk(pat.done_when, cjk), 1000),
        })

    # Pattern phải đứng trên ≥2 trích dẫn thật; không pattern nào đạt thì hạ chuẩn
    # xuống 1; vẫn không có thì giữ nhưng hạ confidence và nói thẳng.
    grounded = [p for p in patterns if len(p["quotes"]) >= 2] or [p for p in patterns if p["quotes"]]
    report["patterns_dropped"] = len(patterns) - len(grounded) if grounded else 0
    ungrounded = bool(patterns) and not grounded
    patterns = grounded or patterns
    for p in patterns:
        p["sample_count"] = max(len(p["quotes"]), min(int(p["sample_count"] or 0), len(verbatims)))

    confidence = float(out.confidence)
    if confidence > 1:
        confidence /= 100
    confidence = min(max(confidence, 0.0), 1.0)
    limitations = [_strip_cjk(x, cjk) for x in out.limitations if x and x.strip()]
    if ungrounded or (verbatims and not patterns):
        confidence = min(confidence, 0.5)
        limitations.append("Không trích được phản hồi gốc nào khớp nguyên văn — các cơ chế nêu "
                           "trên chưa được đối chiếu với dữ liệu thật.")
    report["confidence"] = [out.confidence, confidence]
    content = {
        "headline": _strip_cjk(out.headline, cjk),
        "answer": _strip_cjk(out.answer, cjk),
        "patterns": patterns,
        "non_obvious": [_strip_cjk(x, cjk) for x in out.non_obvious if x and x.strip()],
        "label_blindspot": _strip_cjk(out.label_blindspot, cjk),
        "confidence": confidence,
        "limitations": [x for x in limitations if x],
    }
    report["cjk_sentences_removed"] = cjk[0]
    return content


def synth_inputs(
    state: UnderstandState, evidence: list[dict[str, Any]]
) -> tuple[list[dict[str, Any]], str]:
    """(verbatim refs, user payload) của synthesizer v4 — dùng chung với
    scripts/eval_understand_synthesis.py để harness đo đúng prompt production."""
    verbatims = _verbatim_refs(state)
    label_evidence = [
        {"evidence_id": e["evidence_id"], "tool": e["tool"],
         "filters": (e.get("params") or {}).get("filters"),
         "statement": e["statement"][:_PROMPT_STATEMENT_MAX]}
        for e in evidence if e.get("tool") not in _VERBATIM_TOOLS
    ]
    user_payload = json.dumps(
        {
            "question": state["question"],
            "review_feedback": state.get("review_feedback"),
            "product": (state.get("product_context") or {}).get("product_name"),
            "sample_note": _sample_note(verbatims, label_evidence),
            "label_evidence": label_evidence,
            "verbatims": [{"ref": v["ref"], "source": v["source"], "sentiment": v["sentiment"],
                           "text": v["text"]} for v in verbatims],
            "evaluations": _compact_evaluations(state.get("evaluations", []), 5),
        },
        ensure_ascii=False,
    )
    return verbatims, user_payload


def synthesizer(state: UnderstandState) -> dict[str, Any]:
    """Tổng hợp câu trả lời (plan 47, understand-v4): đọc phản hồi gốc qua ref ngắn,
    gọi tên cơ chế hỏng + trích dẫn + ca tái hiện; server kiểm trích dẫn và evidence
    whitelist (§38/§42) trước khi thành InsightDraft."""
    evidence = [e for e in state.get("evidence", []) if _usable_evidence(e)]
    if not evidence:
        return {"draft_insight": _limited_insight(state)}
    verbatims, user_payload = synth_inputs(state, evidence)
    settings = get_settings()
    try:
        out = chat_structured(
            _SYNTH_SYSTEM,
            user_payload,
            SharpInsight,
            call_type=LlmCallType.synthesize,
            prompt_version=_SYNTH_PROMPT_VERSION,
            analysis_run_id=uuid.UUID(state["run_id"]),
            temperature=settings.UNDERSTAND_SYNTHESIZE_TEMPERATURE,
        )
    except LLMStructureError:
        return {"draft_insight": _limited_insight(state)}

    report: dict[str, Any] = {"quotes_total": 0, "quotes_dropped": 0, "quotes_remapped": 0}
    content = _apply_sharp_guards(out, verbatims, report)
    quoted_ids = {q["ref"] for p in content["patterns"] for q in p["quotes"]}
    by_ref = {v["ref"]: v for v in verbatims}
    # Bảng đếm trước, rồi các lần đọc có câu được trích — thứ tự hiển thị "dựa trên".
    evidence_ids = list(dict.fromkeys(
        [e["evidence_id"] for e in evidence if e.get("tool") not in _VERBATIM_TOOLS]
        + [by_ref[r]["evidence_id"] for r in sorted(quoted_ids)]
    )) or [e["evidence_id"] for e in evidence]

    groups: dict[str, int] = {}
    for v in verbatims:
        key = v.get("sentiment") or "all"
        groups[key] = groups.get(key, 0) + 1
    draft: dict[str, Any] = {
        "title": _clip(content["headline"], 255),
        "finding": _clip(content["answer"], 2000),
        "finding_confidence": content["confidence"],
        "hypothesis_statement": None,
        "hypothesis_confidence": None,
        "affected_context": {
            "format": _SYNTH_PROMPT_VERSION,
            "patterns": content["patterns"],
            "non_obvious": content["non_obvious"],
            "label_blindspot": content["label_blindspot"] or None,
            "sample": {"verbatims_read": len(verbatims), "by_sentiment": groups},
        },
        "impact": [f"{p['name']}: {p['pain']}" for p in content["patterns"] if p["pain"]],
        "limitations": content["limitations"],
        "evidence_ids": evidence_ids,
    }

    if all(e.get("tool") in _VERBATIM_TOOLS for e in evidence):
        if re.search(r"không có (?:phản hồi|bằng chứng|vấn đề)|no (?:user )?(?:feedback|reports|complaints|evidence)",
                     f"{draft['title']} {draft['finding']}", re.IGNORECASE):
            draft = _limited_insight(state)
        else:
            draft["finding_confidence"] = min(draft["finding_confidence"], .7)
        draft.setdefault("limitations", []).append("Chỉ dựa trên mẫu phản hồi đã đọc; chưa đại diện toàn bộ sản phẩm.")
    if _is_temporal(state) and not _has_tool(state, "compare_periods"):
        # Câu hỏi giả định "tăng/giảm" mà không đo xu hướng → không được trình bày
        # như đã xác nhận; hạ trần confidence + nói thẳng giới hạn (§41–42).
        draft["finding_confidence"] = min(draft["finding_confidence"], .6)
        draft.setdefault("limitations", []).append(
            "Chưa kiểm chứng xu hướng theo thời gian (không có compare_periods) — "
            "chưa xác nhận được mức tăng/giảm mà câu hỏi giả định."
        )
    report["finding_confidence"] = [out.confidence, draft["finding_confidence"]]
    report["verbatims"] = len(verbatims)
    report["patterns_kept"] = len((draft.get("affected_context") or {}).get("patterns") or [])
    if (report["quotes_dropped"] or report["quotes_remapped"] or report.get("patterns_dropped")
            or report.get("cjk_sentences_removed") or report["finding_confidence"][0] != draft["finding_confidence"]):
        _trace(state, "synthesizer:guard", report)
    return {"draft_insight": draft}


def _limited_insight(state: UnderstandState) -> dict[str, Any]:
    """VoC OS §60 generate_limited_insight — không đủ evidence → nói thẳng."""
    return {
        "title": f"Không đủ bằng chứng: {state['question'][:180]}",
        "finding": "Không thu thập đủ evidence để trả lời câu hỏi trong giới hạn "
        "iteration/budget. Các bước đã thử: "
        + ", ".join(
            h.get("tool", "?") if isinstance(h, dict) else str(h)
            for h in state.get("tool_history", [])[-6:]
        ),
        "finding_confidence": 0.3,
        "hypothesis_statement": None,
        "hypothesis_confidence": None,
        "affected_context": {},
        "impact": [],
        "limitations": ["Investigation dừng sớm — kết luận tạm thời, cần thêm dữ liệu."],
        "evidence_ids": [e["evidence_id"] for e in state.get("evidence", []) if _usable_evidence(e)][-5:],
    }


# ---------------------------------------------------------------- persist + HITL


def persist_insight(state: UnderstandState) -> dict[str, Any]:
    """INSERT insight status=pending + interrupt Gate #2 (payload cho human).

    Node chạy LẠI từ đầu khi resume (LangGraph semantics) — persist idempotent
    theo (run_id, title): row đã tồn tại thì tái dùng, KHÔNG INSERT lần 2.
    """
    draft = state["draft_insight"] or {}
    run_id = uuid.UUID(state["run_id"])
    with SessionLocal() as db:
        from app.models.insight import Insight

        insight = db.scalars(
            select(Insight).where(
                Insight.run_id == run_id, Insight.title == draft["title"]
            )
        ).first()
        if insight is None:
            insight = Insight_(
                db,
                draft,
                run_id=run_id,
                product_id=uuid.UUID(state["product_id"]),
            )
            db.add(insight)
            db.commit()
            db.refresh(insight)
            # Chỉ lần INSERT đầu (node chạy lại khi resume) — tránh event trùng.
            _trace(state, "gate2:awaiting_review",
                   {"insight_id": str(insight.id), "draft": draft},
                   trace_update={"output": {"insight_id": str(insight.id),
                                            "title": draft.get("title"),
                                            "finding": draft.get("finding"),
                                            "finding_confidence": draft.get("finding_confidence")}})
        insight_id = str(insight.id)

    evidence_summaries = [
        {"evidence_id": e["evidence_id"], "statement": e["statement"]}
        for e in state.get("evidence", [])
        if e["evidence_id"] in draft.get("evidence_ids", [])
    ]
    # LẦN ĐẦU: raise GraphInterrupt TẠI ĐÂY; lần resume: interrupt() trả payload.
    decision = interrupt(
        {
            "insight_id": insight_id,
            "insight": draft,
            "evidence": evidence_summaries,
            "options": ["approve", "edit", "investigate_more", "reject"],
            "question": state.get("question"),
        }
    )
    return {"decision": dict(decision), "insights_created": [insight_id]}


def Insight_(db: Session, draft: dict, *, run_id: uuid.UUID, product_id: uuid.UUID):
    from app.models.insight import Insight

    return Insight(
        product_id=product_id,
        run_id=run_id,
        title=draft["title"],
        finding=draft["finding"],
        finding_confidence=draft["finding_confidence"],
        hypothesis=(
            {
                "statement": draft.get("hypothesis_statement"),
                "confidence": draft.get("hypothesis_confidence"),
            }
            if draft.get("hypothesis_statement")
            else None
        ),
        affected_context=draft.get("affected_context", {}),
        impact=draft.get("impact", []),
        limitations=draft.get("limitations", []),
        evidence=draft.get("evidence_ids", []),
        status="pending",
    )


def apply_decision(state: UnderstandState) -> dict[str, Any]:
    """Gate #2: approve | edit (re-sanitize) | investigate_more | reject (§43)."""
    decision = state.get("decision") or {}
    action = decision.get("action")
    insight_id = uuid.UUID(state["insights_created"][-1])
    from app.models.enums import InsightReviewAction
    from app.models.insight import Insight
    from app.models.insight_review import InsightReview

    original = {k: (state.get("draft_insight") or {}).get(k) for k in
                ("title", "finding", "finding_confidence", "hypothesis_statement",
                 "hypothesis_confidence", "affected_context", "impact", "limitations",
                 "evidence_ids")}

    final_status = {
        "approve": "approved",
        "edit": "edited",
        "reject": "rejected",
        "investigate_more": "investigating",
    }.get(action, "approved")

    edited_value = None
    with SessionLocal() as db:
        insight = db.get(Insight, insight_id)
        if insight is not None:
            if action == "edit":
                edited = decision.get("edited_insight") or {}
                # RE-SANITIZE text human gõ trước persist (PII boundary)
                new_title = edited.get("title") or insight.title
                new_finding = edited.get("finding") or insight.finding
                s_title = sanitize(str(new_title))
                s_finding = sanitize(str(new_finding))
                insight.title = s_title.sanitized_text or insight.title
                insight.finding = s_finding.sanitized_text or insight.finding
                edited_value = {"title": insight.title, "finding": insight.finding}
            insight.status = final_status

            reviewer_id = uuid.UUID(decision["reviewer_id"])
            db.add(
                InsightReview(
                    insight_id=insight_id,
                    original_value=original,
                    edited_value=edited_value,
                    action=InsightReviewAction(action),
                    reason=decision.get("reason"),
                    reviewer_id=reviewer_id,
                )
            )
            if action != "investigate_more":
                run = db.get(AnalysisRun, uuid.UUID(state["run_id"]))
                if run is not None:
                    run.status = RunStatus.completed
                    run.processed_count = 1
                    run.completed_at = datetime.now(timezone.utc)
            db.commit()

            # Decision memory (§52–53, plan 27) — agent draft vs human quyết
            from app.models.enums import DecisionSubject
            from app.services.decision_log import log_decision

            log_decision(
                db,
                product_id=insight.product_id,
                subject_type=DecisionSubject.insight,
                subject_id=insight_id,
                agent_value=original,
                human_value={
                    "action": action,
                    "edited_insight": decision.get("edited_insight"),
                },
                reason=decision.get("reason"),
                reviewer_id=reviewer_id,
            )

    # reason/edited_insight đã re-sanitize ở runner trước khi vào checkpoint.
    _trace(state, "gate2:decision",
           {"action": action, "final_status": final_status, "reason": decision.get("reason"),
            "edited": edited_value},
           trace_update={"metadata": {"gate2_decision": action}})
    tracing.trace_score(run_id=state.get("run_id"), name="gate2_decision",
                        value=str(action), comment=decision.get("reason"))

    if action == "investigate_more":
        # quay lại planner với feedback — clear draft, tăng iteration
        return {
            "final_status": final_status,
            "draft_insight": None,
            "iteration": state.get("iteration", 0) + 1,
            "next_action": None,
            "review_round_start": len(state.get("evaluations", [])),
            "review_round_tool_start": len(state.get("tool_history", [])),
            "review_feedback": decision.get("reason"),
        }
    return {"final_status": final_status}
