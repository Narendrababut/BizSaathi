"""item category and brand

Revision ID: 297de8a46f3e
Revises: 6b9da2d04152
Create Date: 2026-12-15 18:51:04.838850
"""

import sqlalchemy as sa
from alembic import op

revision = '297de8a46f3e'
down_revision = '6b9da2d04152'
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table('items', schema=None) as batch_op:
        batch_op.add_column(sa.Column('category', sa.String(length=60), nullable=True))
        batch_op.add_column(sa.Column('brand', sa.String(length=60), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table('items', schema=None) as batch_op:
        batch_op.drop_column('brand')
        batch_op.drop_column('category')
