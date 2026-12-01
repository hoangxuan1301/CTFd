"""Create Admin Event Center tables

Revision ID: aec000100001
Revises:
Create Date: 2026-12-01 00:00:00.000000

"""
import sqlalchemy as sa

from CTFd.plugins.migrations import get_all_tables

revision = "aec000100001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade(op=None):
    tables = set(get_all_tables(op=op))

    if "aec_first_bloods" not in tables:
        op.create_table(
            "aec_first_bloods",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column(
                "challenge_id",
                sa.Integer(),
                sa.ForeignKey("challenges.id", ondelete="CASCADE"),
                nullable=False,
                unique=True,
            ),
            sa.Column(
                "solve_id",
                sa.Integer(),
                sa.ForeignKey("submissions.id", ondelete="SET NULL"),
                nullable=True,
            ),
            sa.Column("account_id", sa.Integer(), nullable=False),
            sa.Column("user_id", sa.Integer(), nullable=True),
            sa.Column("team_id", sa.Integer(), nullable=True),
            sa.Column("account_name", sa.String(length=255), nullable=False),
            sa.Column("user_name", sa.String(length=255), nullable=True),
            sa.Column("challenge_name", sa.String(length=255), nullable=False),
            sa.Column("solved_at", sa.DateTime(), nullable=False),
            sa.Column("created_at", sa.DateTime(), nullable=False),
        )

    if "aec_top3_state" not in tables:
        op.create_table(
            "aec_top3_state",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column(
                "initialized", sa.Boolean(), nullable=False, server_default=sa.false()
            ),
            sa.Column("top3_json", sa.Text(), nullable=False, server_default="[]"),
            sa.Column("updated_at", sa.DateTime(), nullable=False),
        )

    if "aec_events" not in tables:
        op.create_table(
            "aec_events",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("event_type", sa.String(length=32), nullable=False),
            sa.Column("subtype", sa.String(length=32), nullable=True),
            sa.Column("payload_json", sa.Text(), nullable=False),
            sa.Column("created_at", sa.DateTime(), nullable=False),
        )
        op.create_index("ix_aec_events_event_type", "aec_events", ["event_type"])
        op.create_index("ix_aec_events_created_at", "aec_events", ["created_at"])

    if "aec_admin_settings" not in tables:
        op.create_table(
            "aec_admin_settings",
            sa.Column(
                "user_id",
                sa.Integer(),
                sa.ForeignKey("users.id", ondelete="CASCADE"),
                primary_key=True,
            ),
            sa.Column(
                "fb_notify", sa.Boolean(), nullable=False, server_default=sa.true()
            ),
            sa.Column(
                "fb_sound", sa.Boolean(), nullable=False, server_default=sa.true()
            ),
            sa.Column(
                "fb_anim", sa.Boolean(), nullable=False, server_default=sa.true()
            ),
            sa.Column(
                "top3_notify", sa.Boolean(), nullable=False, server_default=sa.true()
            ),
            sa.Column(
                "top3_sound", sa.Boolean(), nullable=False, server_default=sa.true()
            ),
            sa.Column(
                "top3_anim", sa.Boolean(), nullable=False, server_default=sa.true()
            ),
            sa.Column(
                "cd_enabled", sa.Boolean(), nullable=False, server_default=sa.true()
            ),
            sa.Column(
                "cd_sound", sa.Boolean(), nullable=False, server_default=sa.true()
            ),
            sa.Column(
                "cd_effects", sa.Boolean(), nullable=False, server_default=sa.true()
            ),
            sa.Column("updated_at", sa.DateTime(), nullable=False),
        )


def downgrade(op=None):
    tables = set(get_all_tables(op=op))
    if "aec_admin_settings" in tables:
        op.drop_table("aec_admin_settings")
    if "aec_events" in tables:
        op.drop_index("ix_aec_events_created_at", table_name="aec_events")
        op.drop_index("ix_aec_events_event_type", table_name="aec_events")
        op.drop_table("aec_events")
    if "aec_top3_state" in tables:
        op.drop_table("aec_top3_state")
    if "aec_first_bloods" in tables:
        op.drop_table("aec_first_bloods")
