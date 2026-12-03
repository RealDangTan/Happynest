"""Application settings đọc từ backend/.env — env contract execute-plan §5.

⚠️ QUY TẮC PII/SECRET (AGENTS.md Hard Rule 2): module này KHÔNG BAO GIỜ được
log/print giá trị của SECRET_KEY, LLM_API_KEY, DATABASE_URL... Chỉ tên biến
được phép xuất hiện trong log.

Alias env (decisions.md 2026-08-24): chấp nhận cả tên chuẩn lẫn tên người dùng
từng điền — DATABASE_URL|DB_CONNECT_STRING, EMBEDDING_DIM|EMBEDDING_DIMENSIONS.
"""

from functools import lru_cache
from typing import Literal
from urllib.parse import quote

from pydantic import AliasChoices, Field
from pydantic_settings import BaseSettings, SettingsConfigDict

#: Use case có knob `MODEL_<USE_CASE>` trong .env (plan 30) — thứ tự chỉ để
#: hiển thị; resolve luôn theo tên.
MODEL_USE_CASES: tuple[str, ...] = (
    "schema_map",           # LISTEN import mapping (Gate #1)
    "enrich",               # JEV-role: enrichment/classify (task đóng)
    "taxonomy_generate",    # GPT-role: sinh taxonomy (task mở)
    "topic_recommend",      # GPT-role: đề xuất topic từ pool uncategorized
    "cluster_name",         # đặt tên cluster
    "insight",              # generate insight (dự phòng — caller hiện qua understand)
    "understand",           # UNDERSTAND graph (plan/evaluate)
    "understand_synthesize",  # UNDERSTAND viết câu trả lời (plan 47) — rỗng → understand
    "act",                  # ACT agent
)

#: Use case con rơi về use case cha khi knob riêng rỗng (plan 47): bước viết câu
#: trả lời dùng model mạnh hơn nhưng vẫn theo MODEL_UNDERSTAND nếu owner xóa knob.
_MODEL_USE_CASE_PARENT: dict[str, str] = {"understand_synthesize": "understand"}

#: Giá trị REASONING_<USE_CASE> → `extra_body.reasoning` của OpenRouter. Model rẻ
#: đời mới (deepseek-v4.1-flash, glm-5.3) bật reasoning mặc định và có thể đốt hết
#: max_tokens trước khi ra JSON (thí nghiệm plan 47).
_REASONING_LEVELS = frozenset({"minimal", "low", "medium", "high"})


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",  # .env người dùng có thể dư biến — không chết app
    )

    # --- App ---
    APP_ENV: str = "dev"
    SECRET_KEY: str = ""  # Phase 04 enforce bắt buộc khi bật JWT
    CORS_ORIGINS: str = "http://localhost:3000"

    # Dedicated operator credential; unrelated to user JWTs. Empty disables scraping.
    METRICS_TOKEN: str = ""
    OBSERVABILITY_LOG_DIR: str = "storage/observability"

    # --- Database ---
    DATABASE_URL: str = Field(
        validation_alias=AliasChoices("DATABASE_URL", "DB_CONNECT_STRING"),
    )

    # --- LLM provider (OpenAI-compatible) ---
    LLM_BASE_URL: str = ""
    LLM_API_KEY: str = ""
    LLM_MODEL: str = ""
    LLM_MAX_TOKENS: int = 8192  # cap max_tokens per call — OpenRouter 402 khi mặc định model max vượt credit afford
    #: Deadline TỔNG mỗi lượt chat (2026-11-05): OpenRouter đệm keep-alive cho request
    #: non-streaming nên read-timeout 120 s của SDK không kích hoạt — e2e thấy call
    #: treo 10+ phút làm run UNDERSTAND kẹt 'running'.
    LLM_CALL_DEADLINE_S: float = 90.0

    # --- Model routing per use case (plan 30): rỗng → fallback LLM_MODEL ---
    MODEL_SCHEMA_MAP: str = ""
    MODEL_ENRICH: str = ""
    MODEL_TAXONOMY_GENERATE: str = ""
    MODEL_TOPIC_RECOMMEND: str = ""
    MODEL_CLUSTER_NAME: str = ""
    MODEL_INSIGHT: str = ""
    MODEL_UNDERSTAND: str = ""
    #: Plan 47: bước tổng hợp cần đọc 60–80 phản hồi gốc và gọi tên cơ chế hỏng —
    #: qwen3-30b viết chung chung; deepseek-v4.1-flash ~0,003 USD/lần, trích dẫn
    #: khớp 18/18. "z-ai/glm-5.3" sắc hơn (~0,02 USD) — đổi bằng env.
    MODEL_UNDERSTAND_SYNTHESIZE: str = "deepseek/deepseek-v4.1-flash"
    MODEL_ACT: str = ""
    #: off | minimal | low | medium | high; rỗng = không gửi (để provider mặc định).
    REASONING_UNDERSTAND_SYNTHESIZE: str = "off"
    UNDERSTAND_SYNTHESIZE_TEMPERATURE: float = Field(default=0.7, ge=0.0, le=1.5)

    # --- Enrich engine (plan 32/34): "jev" CHỈ bật sau khi Spike S7 PASS ---
    ENRICH_ENGINE: Literal["llm", "jev"] = "llm"
    JEV_API_BASE: str = ""
    JEV_API_KEY: str = ""
    JEV_MODEL: str = "jev-latest"
    ENRICH_TOPIC_CONFIDENCE_FLOOR: float = 0.60  # dưới mốc này → UNCATEGORIZED
    EMBEDDING_BASE_URL: str = ""  # nếu rỗng → fallback LLM_BASE_URL (Phase 08)
    EMBEDDING_API_KEY: str = ""   # nếu rỗng → fallback LLM_API_KEY
    EMBEDDING_MODEL: str = ""
    EMBEDDING_DIM: int = Field(
        default=1536,
        validation_alias=AliasChoices("EMBEDDING_DIM", "EMBEDDING_DIMENSIONS"),
    )

    # --- Pipeline thresholds ---
    CLASSIFY_CONFIDENCE_REVIEW_BELOW: float = 0.60
    HIGH_SEVERITY_CONFIDENCE_REVIEW_BELOW: float = 0.75
    # Phase 13 stretch: few-shot từ correction gần nhất — TĂNG chi phí token,
    # mặc định TẮT (plan 13 §3.5).
    CLASSIFY_FEWSHOT_ENABLED: bool = False

    # --- Clustering trend (Phase 14, hằng số chốt cứng plan §3 Task 2) ---
    CLUSTER_MIN_SIZE: int = 10        # min_cluster_size HDBSCAN (S4 sweep {5,10,15})
    CLUSTER_WINDOW_DAYS: int = 30     # cửa sổ "hiện tại" cho trend
    CLUSTER_SPIKE_RATIO: float = 2.0
    CLUSTER_SPIKE_MIN_CURRENT: int = 5
    CLUSTER_EMERGING_MIN: int = 3

    # --- Insight engine (Phase 15): cap số cụm xử lý mỗi lượt run để kiềm chế
    # chi phí LLM (spec §8 rủi ro "hết tín dụng") ---
    INSIGHT_MAX_CLUSTERS: int = 10

    # --- Agent graph (Phase 19): biên an toàn chốt cứng plan §2 — router
    # LLM tự do chọn bước nhưng bị khóa trong 2 trần này ---
    AGENT_MAX_STEPS: int = 12              # vượt cap → buộc nhánh finish
    AGENT_LLM_BUDGET_PER_RUN: int = 24     # COUNT llm_call_logs trước MỌI call tốn LLM
    AGENT_TOP_CLUSTERS: int = 3            # số target tối đa mỗi run
    AGENT_RISK_PRIORITY_THRESHOLD: float = 0.70   # risk gate: suggested_priority ≥
    AGENT_RISK_SEVERITY_SHARE: float = 0.30       # risk gate: share(high,critical) ≥

    # --- Analytics engine / UNDERSTAND limits (VoC OS §40, plan 24/25) ---
    MAX_RAW_FEEDBACK_PER_TOOL: int = 30
    MAX_TOTAL_VERBATIMS: int = 80
    UNDERSTAND_MAX_ITERATIONS: int = 8
    UNDERSTAND_LLM_BUDGET_PER_RUN: int = 18  # COUNT llm_call_logs (plan+evaluate+synthesize)

    # --- ACT priority formula (VoC OS §49, plan 26) — weights configurable,
    # công thức DETERMINISTIC ở services/act_agent.py; đổi weight qua env ---
    PRIORITY_WEIGHT_IMPACT: float = 0.4
    PRIORITY_WEIGHT_URGENCY: float = 0.3
    PRIORITY_WEIGHT_CONFIDENCE: float = 0.2
    PRIORITY_WEIGHT_EFFORT: float = 0.1
    ACT_RELEVANCE_THRESHOLD: float = 0.5  # relevance ≥ → sinh candidate action

    # --- LISTEN import (plan 22): raw CSV lưu DISK local (decisions
    # 2026-08-28 — chưa có Supabase Storage credentials) ---
    IMPORT_STORAGE_DIR: str = "storage/imports"
    ANALYSIS_MAX_ITEMS_PER_RUN: int = 100
    ANALYSIS_BATCH_SIZE: int = 10
    ANALYSIS_WORKERS: int = Field(default=3, ge=1, le=4)

    # --- Taxonomy (plan 46): tự sinh đề xuất nền sau import + sinh 2 lượt ---
    #: Import xong (≥1 dòng) → tự tạo job sinh đề xuất taxonomy (bản nháp, người
    #: vẫn phải bấm Áp dụng). Test suite tắt qua env để không gọi LLM thật.
    TAXONOMY_AUTO_GENERATE_AFTER_IMPORT: bool = True
    #: Số phản hồi tối đa làm căn cứ khi sinh chủ đề con cho MỘT chủ đề cha.
    TAXONOMY_CHILD_SAMPLE_SIZE: int = Field(default=25, ge=5, le=60)
    #: Job `running` quá mốc này coi là treo (server chết giữa chừng) → failed.
    TAXONOMY_JOB_STALE_MINUTES: int = Field(default=15, ge=1)

    # --- Closed-loop impact (Phase 20): cửa sổ đo trước/sau mốc ticket draft ---
    IMPACT_WINDOW_DAYS: int = 7

    # --- Tracing (Langfuse Cloud EU) ---
    LANGFUSE_PUBLIC_KEY: str = ""
    LANGFUSE_SECRET_KEY: str = ""
    LANGFUSE_BASE_URL: str = "https://cloud.langfuse.com"
    LANGFUSE_TRACING_ENABLED: bool = True
    PROMPT_VERSION: str = "v1"

    # --- Google OAuth (đăng nhập bằng Google; decisions.md 2026-10-23) ---
    # Rỗng CLIENT_ID/SECRET = tính năng TẮT (GET /api/auth/google/login → 503).
    # GOOGLE_REDIRECT_URI phải khớp 1:1 với "Authorized redirect URI" của OAuth
    # client trên Google Cloud Console (vd http://localhost:8000/api/auth/google/callback).
    GOOGLE_CLIENT_ID: str = ""
    GOOGLE_CLIENT_SECRET: str = ""
    GOOGLE_REDIRECT_URI: str = ""

    @property
    def cors_origins_list(self) -> list[str]:
        """CORS_ORIGINS là chuỗi phân tách phẩy trong .env → list cho middleware."""
        return [o.strip() for o in self.CORS_ORIGINS.split(",") if o.strip()]

    def llm_model_for(self, use_case: str) -> str:
        """Resolve model theo use case (plan 30): `MODEL_<USE_CASE>` →
        `LLM_MODEL`. Use case lạ (không có knob) → `LLM_MODEL` luôn."""
        field = f"MODEL_{use_case.upper()}"
        value = getattr(self, field, "") if hasattr(self, field) else ""
        if value:
            return value
        parent = _MODEL_USE_CASE_PARENT.get(use_case)
        return self.llm_model_for(parent) if parent else self.LLM_MODEL

    def llm_reasoning_for(self, use_case: str | None) -> dict | None:
        """`REASONING_<USE_CASE>` → body `reasoning` cho OpenRouter; None = không gửi."""
        if not use_case:
            return None
        raw = str(getattr(self, f"REASONING_{use_case.upper()}", "") or "").strip().lower()
        if raw in {"off", "none", "false", "0"}:
            return {"enabled": False}
        if raw in _REASONING_LEVELS:
            return {"effort": raw}
        return None

    @property
    def model_routing_map(self) -> dict[str, str]:
        """Map use_case → model đã resolve — /api/health expose để owner tự
        kiểm chứng routing mà không phải đoán từ log."""
        return {uc: self.llm_model_for(uc) for uc in MODEL_USE_CASES}

    @property
    def database_url_sqla(self) -> str:
        """DATABASE_URL chuẩn hóa thành URL SQLAlchemy psycopg, userinfo percent-encoded.

        Password Supabase có thể chứa '@' ':' '/' — tách userinfo ở ký tự '@'
        CUỐI CÙNG (RFC 3986) rồi percent-encode, cùng cách
        `scripts/spikes/_common.py::sqlalchemy_db_url` đã chạy PASS ở spike S3/S6.
        """
        url = self.DATABASE_URL.strip()
        scheme_sep = url.find("://")
        if scheme_sep < 0:
            raise ValueError("DATABASE_URL thiếu scheme (postgresql:// hoặc postgresql+psycopg://)")
        scheme_raw = url[:scheme_sep]
        body = url[scheme_sep + 3 :]
        if scheme_raw in ("postgres", "postgresql"):
            scheme = "postgresql+psycopg"
        elif scheme_raw == "postgresql+psycopg":
            scheme = scheme_raw
        else:
            raise ValueError(f"Scheme DB không hỗ trợ: {scheme_raw}")
        userinfo, sep, hostport_path = body.rpartition("@")
        if not sep or not userinfo:
            return f"{scheme}://{body}"
        user, _, password = userinfo.partition(":")
        return (
            f"{scheme}://{quote(user, safe='')}:{quote(password, safe='')}"
            f"@{hostport_path}"
        )


@lru_cache
def get_settings() -> Settings:
    return Settings()
