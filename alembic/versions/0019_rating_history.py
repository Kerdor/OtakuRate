"""Add immutable rating history and soft deletion."""

import sqlalchemy as sa
from alembic import op

revision = "0019"
down_revision = "0018"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("user_ratings") as batch_op:
        batch_op.add_column(sa.Column("rating_profile_id", sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column("review", sa.Text(), nullable=True))
        batch_op.add_column(sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True))
        batch_op.create_foreign_key(
            "fk_user_ratings_rating_profile_id",
            "rating_profiles",
            ["rating_profile_id"],
            ["id"],
        )

    op.create_table(
        "rating_history",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("user_rating_id", sa.Integer(), sa.ForeignKey("user_ratings.id"), nullable=False),
        sa.Column("overall_rating", sa.Integer(), nullable=False),
        sa.Column("criteria_values", sa.JSON(), nullable=False),
        sa.Column("review", sa.Text(), nullable=True),
        sa.Column("rating_profile_id", sa.Integer(), sa.ForeignKey("rating_profiles.id"), nullable=True),
        sa.Column("rating_profile_version", sa.Integer(), nullable=False),
        sa.Column("profile_snapshot", sa.JSON(), nullable=False),
        sa.Column("event_type", sa.String(length=16), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_rating_history_user_rating_id", "rating_history", ["user_rating_id"])


def downgrade() -> None:
    op.drop_index("ix_rating_history_user_rating_id", table_name="rating_history")
    op.drop_table("rating_history")
    with op.batch_alter_table("user_ratings") as batch_op:
        batch_op.drop_constraint("fk_user_ratings_rating_profile_id", type_="foreignkey")
        batch_op.drop_column("deleted_at")
        batch_op.drop_column("review")
        batch_op.drop_column("rating_profile_id")
