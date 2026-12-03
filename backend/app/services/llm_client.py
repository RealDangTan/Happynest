"""LLM chat client — chuỗi fallback cấu trúc đầu ra ĐÃ KHÓA (execute-plan §1):

    Mode A: response_format=json_schema (strict)  ← mặc định, S2 chứng minh 10/10
      ↓ provider lỗi / JSON hỏng
    Mode B: prompt-JSON + strip code fence + Pydantic validate
      ↓ ValidationError
    retry MỘT lần kèm text lỗi validate
      ↓ vẫn fail
    LLMStructureError

Sau MỖI call API (kể cả call lỗi): đo latency, lấy usage, ghi `llm_call_logs`
+ Langfuse generation; cập nhật module state `_structured_output_mode` cho
`/api/health`.

⚠️⚠️ HỢP ĐỒNG PII (Hard Rule): `system`/`user` PHẢI là text ĐÃ SANITIZE —
client không nhận raw content bao giờ. Không kiểm tra được kỹ thuật nên đây là
hợp đồng quy trình; caller (sanitize → classify) chịu trách nhiệm.
"""

import json
import re
import time
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FuturesTimeout
from threading import Lock
from typing import Any

from pydantic import BaseModel, ValidationError

from app.core.config import get_settings
from app.core.logging import get_logger
from app.models.enums import LlmCallType
from app.services import tracing

logger = get_logger(__name__)

# --- Module state cho /api/health ("json_schema" | "prompt_json" | None) ---
_structured_output_mode: str | None = None

_client: Any | None = None

_FENCE_RE = re.compile(r"^```(?:json)?\s*|\s*```$")
_BRACE_RE = re.compile(r"\{.*\}", re.S)


class LLMStructureError(RuntimeError):
    """Cả fallback chain thất bại — model không trả JSON hợp lệ sau retry."""


#: Map call_type → use case routing (plan 30): chat_structured tự resolve model
#: theo bảng này — caller KHÔNG phải truyền model trừ khi muốn override tường minh.
_CALL_TYPE_USE_CASE: dict[str, str] = {
    "classify": "enrich",
    "enrich": "enrich",  # plan 32: call_type riêng của enricher — KHÔNG bỏ (regression 2026-10-07)
    "schema_map": "schema_map",
    "name_cluster": "cluster_name",
    "generate_insight": "insight",
    "plan": "understand",
    "evaluate": "understand",
    "synthesize": "understand_synthesize",  # plan 47 — rỗng thì rơi về understand
    # route/critic: call_type PG còn sống nhưng graph đã strip (2026-08-28) —
    # map luôn để mọi LlmCallType đều có entry (guard test routing).
    "route": "understand",
    "critic": "understand",
    "act_generate": "act",
    "taxonomy_generate": "taxonomy_generate",
    "topic_recommend": "topic_recommend",
}


def _resolve_model(call_type: LlmCallType, override: str | None) -> str:
    """Model cho một call: override tường minh → routing per use case → LLM_MODEL."""
    if override:
        return override
    settings = get_settings()
    use_case = _CALL_TYPE_USE_CASE.get(call_type.value)
    return settings.llm_model_for(use_case) if use_case else settings.LLM_MODEL


def _resolve_reasoning(call_type: LlmCallType) -> dict | None:
    """Body `reasoning` (OpenRouter) theo use case của call — None = không gửi."""
    return get_settings().llm_reasoning_for(_CALL_TYPE_USE_CASE.get(call_type.value))


def _get_client() -> Any:
    """OpenAI SDK client singleton, base_url override theo locked decision."""
    global _client
    if _client is None:
        from openai import OpenAI  # import muộn — unit test không cần network stack

        settings = get_settings()
        if not settings.LLM_BASE_URL or not settings.LLM_API_KEY:
            raise RuntimeError(
                "LLM chưa cấu hình: cần LLM_BASE_URL + LLM_API_KEY trong .env"
            )
        _client = OpenAI(
            base_url=settings.LLM_BASE_URL,
            api_key=settings.LLM_API_KEY,
            timeout=120,
            max_retries=1,  # SDK-level retry tắt gần hết — retry do chain tự quản
        )
    return _client


class LLMDeadlineExceeded(TimeoutError):
    """Provider không trả lời trong LLM_CALL_DEADLINE_S — xử lý như provider error."""


_deadline_pool: ThreadPoolExecutor | None = None
_deadline_lock = Lock()


def _call_with_deadline(fn: Any, deadline_s: float) -> Any:
    """Chạy `fn` (request provider) với deadline TỔNG.

    httpx/SDK chỉ có read-timeout giữa hai lần nhận byte; OpenRouter gửi byte
    keep-alive khi chờ model nên request non-streaming treo được vô hạn (e2e
    2026-11-05: run UNDERSTAND kẹt >10 phút ở evaluator; trước đó có call 399 s,
    act_generate tới ~50 phút). Hết deadline → raise để fallback chain xử lý như
    provider error; thread worker bị bỏ lại tự kết thúc khi server đóng kết nối."""
    global _deadline_pool
    if deadline_s is None or deadline_s <= 0:
        return fn()
    with _deadline_lock:
        if _deadline_pool is None:
            _deadline_pool = ThreadPoolExecutor(max_workers=16, thread_name_prefix="llm-call")
    future = _deadline_pool.submit(fn)
    try:
        return future.result(timeout=deadline_s)
    except FuturesTimeout:
        future.cancel()
        raise LLMDeadlineExceeded(f"provider không phản hồi sau {deadline_s:g}s") from None


def _extract_json(text: str) -> str:
    """Strip code fence rồi bóc object JSON ngoài cùng (Mode B)."""
    cleaned = _FENCE_RE.sub("", text.strip()).strip()
    m = _BRACE_RE.search(cleaned)
    return m.group(0) if m else cleaned


#: Trần max_tokens theo call_type của agent UNDERSTAND (2026-11-05). Output thật:
#: plan ~70–150, evaluate ~130–450, synthesize ~140–310 token; trần chung
#: LLM_MAX_TOKENS=8192 để model sinh lặp chạy 653 s tới 8192 token rồi ra JSON hỏng.
#: Plan 47: synthesize v4 trả 3–6 pattern kèm trích dẫn nguyên văn — thí nghiệm đo
#: 3,9k–6,1k completion token (deepseek-v4.1-flash 5,4k) → 8000; 2048 cũ cắt cụt JSON.
_MAX_TOKENS_BY_CALL_TYPE: dict[str, int] = {"plan": 1024, "evaluate": 1536, "synthesize": 8000}


def _api_call(
    messages: list[dict[str, str]],
    response_format: dict | None,
    model: str | None = None,
    max_tokens: int | None = None,
    *,
    temperature: float | None = None,
    reasoning: dict | None = None,
) -> tuple[str, dict[str, int] | None]:
    """Một call API thô. Trả (content, usage-dict); raise khi provider lỗi.

    `model`: override tường minh; rỗng → LLM_MODEL toàn cục (plan 30 routing
    đã resolve ở tầng chat_structured nên thường không rỗng). `temperature`
    rỗng = 0 (mặc định cả hệ); `reasoning` → `extra_body.reasoning` (OpenRouter)."""
    kwargs: dict[str, Any] = {
        "model": model or get_settings().LLM_MODEL,
        "messages": messages,
        "temperature": 0 if temperature is None else temperature,
        "max_tokens": min(max_tokens or get_settings().LLM_MAX_TOKENS, get_settings().LLM_MAX_TOKENS),
    }
    if response_format is not None:
        kwargs["response_format"] = response_format
    if reasoning is not None:
        kwargs["extra_body"] = {"reasoning": reasoning}
    client = _get_client()
    resp = _call_with_deadline(
        lambda: client.chat.completions.create(**kwargs),
        get_settings().LLM_CALL_DEADLINE_S,
    )
    content = resp.choices[0].message.content or ""
    usage = None
    raw_usage = getattr(resp, "usage", None)
    if raw_usage is not None:
        usage = {
            "prompt": getattr(raw_usage, "prompt_tokens", 0) or 0,
            "completion": getattr(raw_usage, "completion_tokens", 0) or 0,
        }
    return content, usage


def _record_attempt(  # noqa: PLR0913 — metadata call đủ đầy quan trọng hơn gọn chữ ký
    *,
    name: str,
    input_text_sanitized: str,
    output_text: str,
    schema_name: str,
    call_type: LlmCallType,
    prompt_version: str,
    model: str,
    latency_ms: int,
    usage: dict[str, int] | None,
    error: str | None,
    feedback_id: Any | None,
    analysis_run_id: Any | None,
    session_factory: Any,
    observation: Any | None = None,
) -> None:
    """Ghi CẢ HAI lớp trace cho một attempt. Log-fail chỉ warn — không phá pipeline.

    `observation`: handle Langfuse mở TRƯỚC call (`_start_obs`) để timeline đúng."""
    from app.core.observability import telemetry

    telemetry.record_llm(call_type=call_type, latency_ms=latency_ms,
                         prompt_tokens=usage["prompt"] if usage else None,
                         completion_tokens=usage["completion"] if usage else None,
                         error=bool(error), run_id=analysis_run_id)
    error_short = error[:500] if error else None
    try:
        tracing.trace_llm_call(
            name=name,
            input_text_sanitized=input_text_sanitized,
            output_summary=(output_text or error or "")[:1000],
            usage=usage,
            latency_ms=latency_ms,
            model=model,
            prompt_version=prompt_version,
            error=error_short,
            observation=observation,
            call_type=call_type,
            analysis_run_id=analysis_run_id,
            feedback_id=feedback_id,
        )
    except Exception as exc:  # noqa: BLE001
        logger.warning("trace layer failed: %s", type(exc).__name__)
    try:
        tracing.record_call_log(
            session_factory,
            analysis_run_id=analysis_run_id,
            feedback_id=feedback_id,
            call_type=call_type,
            prompt_version=prompt_version,
            model=model,
            latency_ms=latency_ms,
            prompt_tokens=usage["prompt"] if usage else None,
            completion_tokens=usage["completion"] if usage else None,
            error=error_short,
        )
    except Exception as exc:  # noqa: BLE001 — DB log fail không được chết call chính
        logger.error("llm_call_logs write failed: %s: %s", type(exc).__name__, exc)


def chat_structured(
    system: str,
    user: str,
    schema: type[BaseModel],
    *,
    call_type: LlmCallType = LlmCallType.classify,
    prompt_version: str,
    feedback_id: Any | None = None,
    analysis_run_id: Any | None = None,
    session_factory: Any | None = None,
    model: str | None = None,
    temperature: float | None = None,
) -> BaseModel:
    """Gọi LLM chat ép đầu ra khớp `schema` theo fallback chain khóa ở header.

    ⚠️ `system`/`user` phải là text ĐÃ SANITIZE (xem hợp đồng PII đầu module).

    `call_type`/`prompt_version`: metadata ghi llm_call_logs (classifier truyền
    LlmCallType.classify + PROMPT_VERSION của nó). `session_factory` inject được
    cho unit test — mặc định SessionLocal ứng dụng.

    `model`: override tường minh (hiếm cần); mặc định resolve qua routing per
    use case (plan 30) dựa trên `call_type` — xem `_CALL_TYPE_USE_CASE`.

    `temperature`: rỗng = 0. Reasoning (OpenRouter) tự resolve theo use case
    (`REASONING_<USE_CASE>`, plan 47); chỉ gửi xuống `_api_call` khi có giá trị.
    """
    global _structured_output_mode
    from app.db.session import SessionLocal

    factory = session_factory or SessionLocal
    model_name = _resolve_model(call_type, model)
    max_tokens = _MAX_TOKENS_BY_CALL_TYPE.get(call_type.value)
    call_extra: dict[str, Any] = {}
    if temperature is not None:
        call_extra["temperature"] = temperature
    reasoning = _resolve_reasoning(call_type)
    if reasoning is not None:
        call_extra["reasoning"] = reasoning
    name = f"{call_type.value}:{schema.__name__}"
    base_messages = [
        {"role": "system", "content": system},
        {"role": "user", "content": user},
    ]
    common = dict(
        input_text_sanitized=user,
        call_type=call_type,
        prompt_version=prompt_version,
        model=model_name,
        feedback_id=feedback_id,
        analysis_run_id=analysis_run_id,
        session_factory=factory,
    )

    def validate(content: str) -> BaseModel:
        return schema.model_validate_json(_extract_json(content))

    def _start_obs(attempt: str, messages: list[dict[str, str]]) -> Any:
        # system + toàn bộ lượt user/assistant đã sanitize — đọc lại đúng prompt trên Langfuse
        convo = "\n\n".join(f"[{m['role']}] {m['content']}" for m in messages[1:])
        return tracing.start_llm_observation(
            name=name, model=model_name, input_text_sanitized=convo,
            system_prompt=system, call_type=call_type, prompt_version=prompt_version,
            analysis_run_id=analysis_run_id, feedback_id=feedback_id, attempt=attempt,
        )

    # ---- Mode A: json_schema strict (S2: provider honor 10/10) ----
    fmt = {
        "type": "json_schema",
        "json_schema": {
            "name": schema.__name__,
            # strict CHỈ khi schema đạt chuẩn strict — provider OpenAI trả 400 cho
            # schema Pydantic tự sinh (audit 2026-11-05: ~50% attempt gpt-4o-mini
            # của plan/evaluate/synthesize/name_cluster/schema_map là 400 → phí 1
            # lượt Mode A mỗi call). Non-strict vẫn dẫn hướng + Pydantic validate.
            "strict": _is_strict_schema(schema),
            "schema": _schema_for(schema),
        },
    }
    t0 = time.perf_counter()
    a_error: str | None = None
    result: BaseModel | None = None
    usage_a: dict[str, int] | None = None
    obs = _start_obs("A:json_schema", base_messages)
    try:
        content_a, usage_a = _api_call(base_messages, fmt, model_name, max_tokens=max_tokens, **call_extra)
    except Exception as exc:  # noqa: BLE001 — mọi provider error đều rơi xuống Mode B
        a_error = f"provider: {type(exc).__name__}: {exc}"
        latency = int((time.perf_counter() - t0) * 1000)
        logger.warning("Mode A rejected (%s) → Mode B", a_error[:120])
        _structured_output_mode = "prompt_json"
        _record_attempt(
            name=name, output_text="", latency_ms=latency, usage=None,
            error=a_error, schema_name=schema.__name__, observation=obs, **common,
        )
    else:
        latency = int((time.perf_counter() - t0) * 1000)
        try:
            result = validate(content_a)
            _structured_output_mode = "json_schema"
        except (ValidationError, ValueError, json.JSONDecodeError) as exc:
            a_error = f"validate: {str(exc)[:300]}"
        _record_attempt(
            name=name,
            output_text=content_a,
            latency_ms=latency,
            usage=usage_a,
            error=a_error,
            schema_name=schema.__name__,
            observation=obs,
            **common,
        )
        if result is not None:
            return result

    # ---- Mode B: prompt-JSON + Pydantic validate (+ 1 retry kèm lỗi) ----
    b_messages = [
        {"role": "system", "content": system},
        {"role": "user", "content": user},
        {
            "role": "user",
            "content": (
                "Trả về CHỈ một JSON object hợp lệ khớp schema sau "
                f"(không markdown fence, không text thừa): "
                f"{json.dumps(_schema_for(schema), ensure_ascii=False)}"
            ),
        },
    ]
    last_error = a_error
    for attempt in range(2):
        t0 = time.perf_counter()
        b_error: str | None = None
        content_b, usage_b = "", None
        obs = _start_obs(f"B:prompt_json#{attempt + 1}", b_messages)
        try:
            content_b, usage_b = _api_call(b_messages, None, model_name, max_tokens=max_tokens, **call_extra)
        except Exception as exc:  # noqa: BLE001
            b_error = f"provider: {type(exc).__name__}: {exc}"
            latency = int((time.perf_counter() - t0) * 1000)
            _record_attempt(
                name=name, output_text="", latency_ms=latency, usage=None,
                error=b_error, schema_name=schema.__name__, observation=obs, **common,
            )
            last_error = b_error
            break  # provider chết thì retry cũng chết — dừng sớm
        latency = int((time.perf_counter() - t0) * 1000)
        try:
            result = validate(content_b)
            _structured_output_mode = "prompt_json"
            _record_attempt(
                name=name, output_text=content_b, latency_ms=latency,
                usage=usage_b, error=None,
                schema_name=schema.__name__, observation=obs, **common,
            )
            return result
        except (ValidationError, ValueError, json.JSONDecodeError) as exc:
            b_error = f"validate: {str(exc)[:300]}"
            last_error = b_error
            _record_attempt(
                name=name, output_text=content_b, latency_ms=latency,
                usage=usage_b, error=b_error,
                schema_name=schema.__name__, observation=obs, **common,
            )
            if attempt == 0:  # retry đúng MỘT lần kèm text lỗi
                b_messages.append({"role": "assistant", "content": content_b[:500]})
                b_messages.append({
                    "role": "user",
                    "content": f"JSON trước sai lỗi: {b_error}. "
                               "Trả về lại JSON object đã sửa, CHỈ JSON thôi.",
                })

    raise LLMStructureError(
        f"Fallback chain thất bại sau Mode A + Mode B + 1 retry. Lỗi cuối: {last_error}"
    )


_SCHEMA_CACHE: dict[type[BaseModel], dict] = {}
_STRICT_CACHE: dict[type[BaseModel], bool] = {}
_NON_SCHEMA_KEYS = frozenset({"enum", "const", "default", "description", "title", "examples"})


def _strict_compatible(node: Any) -> bool:
    """Schema có dùng được với structured outputs strict (OpenAI) không: mọi object
    khai báo properties, `additionalProperties: false`, required = toàn bộ khóa,
    không $ref/$defs, không object tự do (dict[str, Any])."""
    if isinstance(node, list):
        return all(_strict_compatible(item) for item in node)
    if not isinstance(node, dict):
        return True
    if "$ref" in node or "$defs" in node:
        return False
    if node.get("type") == "object":
        props = node.get("properties")
        if not isinstance(props, dict):
            return False
        if node.get("additionalProperties") is not False or set(node.get("required", [])) != set(props):
            return False
        return all(_strict_compatible(sub) for sub in props.values()) and all(
            _strict_compatible(v) for k, v in node.items() if k not in _NON_SCHEMA_KEYS | {"properties"}
        )
    return all(_strict_compatible(v) for k, v in node.items() if k not in _NON_SCHEMA_KEYS)


def _is_strict_schema(schema: type[BaseModel]) -> bool:
    if schema not in _STRICT_CACHE:
        _STRICT_CACHE[schema] = _strict_compatible(_schema_for(schema))
    return _STRICT_CACHE[schema]


def _schema_for(schema: type[BaseModel]) -> dict:
    """JSON schema phẳng cho Mode A. Taxonomy có bản tay tối ưu strict-mode;
    schema khác dùng model_json_schema chung (đủ chuẩn OpenAI strict)."""
    if schema not in _SCHEMA_CACHE:
        from app.schemas.enrichment import EnrichmentOut, strict_enrichment_schema
        from app.schemas.taxonomy import (
            Classification,
            TaxonomyProposalOut,
            TopicRecommendationOut,
            strict_classification_schema,
            strict_taxonomy_proposal_schema,
            strict_topic_recommendation_schema,
        )

        custom = getattr(schema, "strict_json_schema", None)
        if callable(custom):
            # Schema tự khai báo bản strict (vd. PlannerOut: enum tool + mọi khóa
            # required) — model_json_schema để khóa default ngoài `required` nên
            # provider được phép BỎ khóa (audit 2026-11-04: planner bỏ "tool").
            _SCHEMA_CACHE[schema] = custom()
        elif schema is Classification:
            _SCHEMA_CACHE[schema] = strict_classification_schema()
        elif schema is TaxonomyProposalOut:
            _SCHEMA_CACHE[schema] = strict_taxonomy_proposal_schema()
        elif schema is TopicRecommendationOut:
            _SCHEMA_CACHE[schema] = strict_topic_recommendation_schema()
        elif schema is EnrichmentOut:
            _SCHEMA_CACHE[schema] = strict_enrichment_schema()
        else:
            _SCHEMA_CACHE[schema] = schema.model_json_schema()
    return _SCHEMA_CACHE[schema]
