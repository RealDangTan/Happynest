"""Bảng taxonomy_jobs — một lượt AI sinh đề xuất taxonomy chạy nền (plan 46).

Proposal trước đây STATELESS (FE giữ trong state) nên không chạy nền được sau
import. Job lưu bản nháp + trạng thái để importer và trang Chủ đề cùng đọc.
Job CHỈ sinh bản nháp — áp dụng vẫn là cổng của người (`/api/taxonomies/apply`).

Chống chạy trùng: partial unique index `(product_id) WHERE status='running'`
(migration 0025) — mỗi sản phẩm tối đa một job đang chạy.
"""

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import DateTime, ForeignKey, Index, Integer, String, Text, func, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class TaxonomyJob(Base):
    __tablename__ = "taxonomy_jobs"
    __table_args__ = (
        Index(
            "ux_taxonomy_jobs_product_running",
            "product_id",
            unique=True,
            postgresql_where=text("status = 'running'"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    product_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("products.id", ondelete="CASCADE"), nullable=False, index=True
    )
    # Import đã kích hoạt job (trigger=import); import bị xoá → giữ job, bỏ liên kết.
    import_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("imports.id", ondelete="SET NULL"), nullable=True, index=True
    )
    # import (tự chạy sau khi nhập) | manual (người bấm sinh)
    trigger: Mapped[str] = mapped_column(String(20), nullable=False)
    # running | completed | failed
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="running")
    # NULL = chờ duyệt (khi completed) | applied | dismissed | superseded
    review_status: Mapped[str | None] = mapped_column(String(20), nullable=True)
    sample_size: Mapped[int] = mapped_column(Integer, nullable=False, default=30)
    context: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    # TaxonomyProposalOut.model_dump() — {"topics": [...]} phẳng, parent = name.
    proposal: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    # Số cha/con, số căn cứ từng chủ đề, lượt gọi LLM… (hiển thị + bằng chứng).
    stats: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
    completed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
