"""Track the latest organizer card for each game.

Revision ID: 0003
Revises: 0002
"""

from alembic import op
import sqlalchemy as sa


revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("games", sa.Column("owner_card_message_id", sa.BigInteger(), nullable=True))


def downgrade() -> None:
    op.drop_column("games", "owner_card_message_id")
