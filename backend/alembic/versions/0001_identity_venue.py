"""Create the P3.01 identity and venue tables."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import ARRAY


revision = "0001_identity_venue"
down_revision = None
branch_labels = None
depends_on = None

_NORMALIZED_EMAIL = (
    r"email = pg_catalog.lower(pg_catalog.btrim(email, U&'\0009\000A\000B\000C\000D\0020"
    r"\0085\00A0\1680\2000\2001\2002\2003\2004\2005\2006\2007\2008\2009\200A"
    r"\2028\2029\202F\205F\3000') COLLATE pg_catalog.pg_unicode_fast)"
    ' COLLATE pg_catalog."C"'
)


def upgrade() -> None:
    op.create_table(
        "venues",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("location", sa.Text(), nullable=False),
        sa.Column("contact_information", sa.Text(), nullable=True),
        sa.Column(
            "supported_sports", ARRAY(sa.Text()), server_default=sa.text("'{}'::text[]"),
            nullable=False,
        ),
    )
    op.create_table(
        "users",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("email", sa.Text(collation="C"), nullable=False),
        sa.Column("password_hash", sa.Text(), nullable=False),
        sa.Column("role", sa.Text(), nullable=False),
        sa.Column("authorized_venue_id", sa.Uuid(), nullable=True),
        sa.ForeignKeyConstraint(
            ["authorized_venue_id"], ["venues.id"], name="fk_users_authorized_venue",
            ondelete="RESTRICT",
        ),
        sa.UniqueConstraint("email", name="uq_users_email"),
        sa.CheckConstraint(_NORMALIZED_EMAIL, name="ck_users_email_normalized"),
        sa.CheckConstraint(
            "(role = 'player' AND authorized_venue_id IS NULL) OR "
            "(role = 'venue_manager' AND authorized_venue_id IS NOT NULL)",
            name="ck_users_role_venue",
        ),
    )
    op.create_table(
        "courts",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column("venue_id", sa.Uuid(), nullable=False),
        sa.Column("label", sa.Text(), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("sport_type", sa.Text(), nullable=True),
        sa.Column("participant_capacity", sa.Integer(), nullable=True),
        sa.ForeignKeyConstraint(
            ["venue_id"], ["venues.id"], name="fk_courts_venue", ondelete="RESTRICT"
        ),
        sa.CheckConstraint("kind IN ('court', 'field')", name="ck_courts_kind"),
        sa.CheckConstraint("participant_capacity > 0", name="ck_courts_positive_capacity"),
    )
    op.create_index("ix_courts_venue_id", "courts", ["venue_id"])


def downgrade() -> None:
    op.drop_index("ix_courts_venue_id", table_name="courts")
    op.drop_table("courts")
    op.drop_table("users")
    op.drop_table("venues")
