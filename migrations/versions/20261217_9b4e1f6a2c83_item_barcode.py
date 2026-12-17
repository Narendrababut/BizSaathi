"""item barcode

Revision ID: 9b4e1f6a2c83
Revises: 9c2e4b7d1a53
Create Date: 2026-12-17 14:00:00
"""

import sqlalchemy as sa
from alembic import op

revision = '9b4e1f6a2c83'
down_revision = '9c2e4b7d1a53'
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table('items', schema=None) as batch_op:
        batch_op.add_column(sa.Column('barcode', sa.String(length=48), nullable=True))
        batch_op.create_unique_constraint('uq_items_business_barcode', ['business_id', 'barcode'])


def downgrade() -> None:
    with op.batch_alter_table('items', schema=None) as batch_op:
        batch_op.drop_constraint('uq_items_business_barcode', type_='unique')
        batch_op.drop_column('barcode')
