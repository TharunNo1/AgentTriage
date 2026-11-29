"""Add application memberships, invitation digests and scoped settings."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "console_applications",
        sa.Column("id", sa.Uuid, primary_key=True),
        sa.Column("service", sa.String(255), unique=True, nullable=False),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("approval_seconds", sa.Integer),
        sa.Column("silence_minutes", sa.Integer),
        sa.Column("version", sa.Integer, nullable=False),
        sa.Column("health", JSONB),
    )
    op.create_table("console_people", sa.Column("subject", sa.String(255), primary_key=True),
                    sa.Column("name", sa.String(100), nullable=False))
    op.create_table(
        "console_memberships",
        sa.Column("app_id", sa.Uuid, sa.ForeignKey("console_applications.id"), primary_key=True),
        sa.Column("subject", sa.String(255), sa.ForeignKey("console_people.subject"), primary_key=True),
        sa.Column("can_write", sa.Boolean, nullable=False),
        sa.Column("can_configure", sa.Boolean, nullable=False),
        sa.CheckConstraint("can_write OR NOT can_configure", name="configure_requires_write"),
    )
    op.create_table(
        "console_invitations",
        sa.Column("digest", sa.String(64), primary_key=True),
        sa.Column("app_id", sa.Uuid, sa.ForeignKey("console_applications.id"), nullable=False),
        sa.Column("email", sa.String(254), nullable=False),
        sa.Column("can_write", sa.Boolean, nullable=False),
        sa.Column("can_configure", sa.Boolean, nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_table(
        "console_config_changes",
        sa.Column("app_id", sa.Uuid, sa.ForeignKey("console_applications.id"), primary_key=True),
        sa.Column("version", sa.Integer, primary_key=True),
        sa.Column("actor", sa.String(255), nullable=False),
        sa.Column("fields", JSONB, nullable=False),
        sa.Column("changed_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_console_incidents_service_created", "incidents",
                    [sa.text("lower(trim(service))"), "created_at", "id"])


def downgrade() -> None:
    op.drop_index("ix_console_incidents_service_created", table_name="incidents")
    for table in ("console_config_changes", "console_invitations", "console_memberships", "console_people", "console_applications"):
        op.drop_table(table)

