"""card order phone

Revision ID: 6b9da2d04152
Revises: 342070361e29
Create Date: 2026-12-15 18:47:38.672611
"""

import sqlalchemy as sa
from alembic import op

revision = '6b9da2d04152'
down_revision = '342070361e29'
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table('businesses', schema=None) as batch_op:
        batch_op.add_column(sa.Column('card_order_phone', sa.String(length=20), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table('businesses', schema=None) as batch_op:
        batch_op.drop_column('card_order_phone')
