"""Create users, games and participants.

Revision ID: 0001
"""

from alembic import op
import sqlalchemy as sa


revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "users",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column("tg_id", sa.BigInteger(), nullable=False),
        sa.Column("first_name", sa.String(255), nullable=False),
        sa.Column("username", sa.String(64), nullable=True),
        sa.UniqueConstraint("tg_id", name="uq_users_tg_id"),
        mysql_engine="InnoDB",
        mysql_charset="utf8mb4",
    )
    op.create_table(
        "games",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column("chat_id", sa.BigInteger(), nullable=False),
        sa.Column("title", sa.String(255), nullable=False),
        sa.Column("owner_id", sa.BigInteger(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("status", sa.Enum("registration", "drawn", "finished"),
                  server_default="registration", nullable=False),
        sa.Column("invite_code", sa.String(10), nullable=False),
        sa.Column("active_chat_id", sa.BigInteger(),
                  sa.Computed("CASE WHEN status = 'finished' THEN NULL ELSE chat_id END", persisted=True)),
        sa.UniqueConstraint("invite_code", name="uq_games_invite_code"),
        sa.UniqueConstraint("active_chat_id", name="uq_games_active_chat_id"),
        mysql_engine="InnoDB",
        mysql_charset="utf8mb4",
    )
    op.create_index("ix_games_chat_id", "games", ["chat_id"])
    op.create_table(
        "participants",
        sa.Column("id", sa.BigInteger(), primary_key=True),
        sa.Column("game_id", sa.BigInteger(), sa.ForeignKey("games.id"), nullable=False),
        sa.Column("user_id", sa.BigInteger(), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("wishlist", sa.Text(), nullable=True),
        sa.Column("recipient_id", sa.BigInteger(), nullable=True),
        sa.Column("notified", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.UniqueConstraint("game_id", "user_id", name="uq_participants_game_user"),
        sa.UniqueConstraint("game_id", "id", name="uq_participants_game_id"),
        sa.UniqueConstraint("game_id", "recipient_id", name="uq_participants_game_recipient"),
        sa.ForeignKeyConstraint(
            ["game_id", "recipient_id"], ["participants.game_id", "participants.id"],
            name="fk_participants_recipient_in_game",
        ),
        mysql_engine="InnoDB",
        mysql_charset="utf8mb4",
    )


def downgrade() -> None:
    op.drop_table("participants")
    op.drop_table("games")
    op.drop_table("users")
