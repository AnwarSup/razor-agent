"""Initial schema — tenants, api_keys, billing.

Revision ID: 001_initial
Revises: None
Create Date: 2026-05-23
"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa

revision: str = "001_initial"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "tenants",
        sa.Column("id", sa.Text, primary_key=True),
        sa.Column("name", sa.Text, nullable=False),
        sa.Column("plan", sa.Text, server_default="free"),
        sa.Column("quota_tokens", sa.Integer, server_default="100000"),
        sa.Column("balance_usd", sa.Float, server_default="0.0"),
        sa.Column("webhook_url", sa.Text),
        sa.Column("webhook_secret", sa.Text),
        sa.Column("created_at", sa.Text, nullable=False),
        sa.Column("metadata", sa.Text, server_default="{}"),
    )
    op.create_table(
        "api_keys",
        sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
        sa.Column("tenant_id", sa.Text, nullable=False),
        sa.Column("key_prefix", sa.Text, nullable=False),
        sa.Column("key_hash", sa.Text, nullable=False, unique=True),
        sa.Column("scopes", sa.Text, server_default="read,execute"),
        sa.Column("revoked", sa.Integer, server_default="0"),
        sa.Column("created_at", sa.Text, nullable=False),
        sa.Column("last_used_at", sa.Text),
    )
    op.create_index("idx_keys_hash", "api_keys", ["key_hash"])
    op.create_index("idx_keys_tenant", "api_keys", ["tenant_id"])


def downgrade() -> None:
    op.drop_index("idx_keys_tenant")
    op.drop_index("idx_keys_hash")
    op.drop_table("api_keys")
    op.drop_table("tenants")
