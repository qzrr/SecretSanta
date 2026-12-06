"""Allow games created in private chats.

Revision ID: 0002
Revises: 0001
"""

from alembic import op
import sqlalchemy as sa


revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.alter_column("games", "chat_id", existing_type=sa.BigInteger(), nullable=True)


def downgrade() -> None:
    op.alter_column("games", "chat_id", existing_type=sa.BigInteger(), nullable=False)
