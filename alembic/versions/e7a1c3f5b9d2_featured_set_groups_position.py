"""add featured_set_groups.position

Revision ID: e7a1c3f5b9d2
Revises: 4b7d9e2f6a13
Create Date: 2026-12-12 06:45:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'e7a1c3f5b9d2'
down_revision: Union[str, Sequence[str], None] = '4b7d9e2f6a13'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    # Existing rows stay NULL (sorted last, then by name) until the next
    # Featured Sets sync fills in the API's own order.
    op.add_column('featured_set_groups', sa.Column('position', sa.Integer(), nullable=True))


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column('featured_set_groups', 'position')
