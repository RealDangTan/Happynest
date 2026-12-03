"""Taxonomy jobs — sinh đề xuất taxonomy chạy nền (plan 46).

Revision ID: 0025
Revises: 0024
Create Date: 2026-12-03

- Bảng `taxonomy_jobs`: bản nháp proposal + trạng thái của một lượt AI sinh
  taxonomy (tự chạy sau import hoặc người bấm). Áp dụng vẫn qua /apply.
- Partial unique index (product_id) WHERE status='running' — mỗi sản phẩm tối
  đa một job đang chạy (chặn race hai import kết thúc cùng lúc).
- product xoá → job xoá theo (CASCADE); import xoá → giữ job, bỏ liên kết.
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0025"
down_revision: Union[str, None] = "0024"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "taxonomy_jobs",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("product_id", sa.Uuid(), nullable=False),
        sa.Column("import_id", sa.Uuid(), nullable=True),
        sa.Column("trigger", sa.String(length=20), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("review_status", sa.String(length=20), nullable=True),
        sa.Column("sample_size", sa.Integer(), nullable=False),
        sa.Column("context", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("proposal", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("stats", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(
            ["product_id"],
            ["products.id"],
            name=op.f("fk_taxonomy_jobs_product_id_products"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["import_id"],
            ["imports.id"],
            name=op.f("fk_taxonomy_jobs_import_id_imports"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_taxonomy_jobs")),
    )
    op.create_index(
        op.f("ix_taxonomy_jobs_product_id"), "taxonomy_jobs", ["product_id"], unique=False
    )
    op.create_index(
        op.f("ix_taxonomy_jobs_import_id"), "taxonomy_jobs", ["import_id"], unique=False
    )
    op.create_index(
        "ux_taxonomy_jobs_product_running",
        "taxonomy_jobs",
        ["product_id"],
        unique=True,
        postgresql_where=sa.text("status = 'running'"),
    )


def downgrade() -> None:
    op.drop_index("ux_taxonomy_jobs_product_running", table_name="taxonomy_jobs")
    op.drop_index(op.f("ix_taxonomy_jobs_import_id"), table_name="taxonomy_jobs")
    op.drop_index(op.f("ix_taxonomy_jobs_product_id"), table_name="taxonomy_jobs")
    op.drop_table("taxonomy_jobs")
