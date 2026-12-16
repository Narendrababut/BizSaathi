"""second selling unit

Revision ID: 2c5ff1d1d712
Revises: 3cfaa380e666
Create Date: 2026-12-16 06:29:29.774354
"""

import sqlalchemy as sa
from alembic import op

import app.models  # noqa: F401

revision = '2c5ff1d1d712'
down_revision = '3cfaa380e666'
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table('items', schema=None) as batch_op:
        batch_op.add_column(sa.Column('alt_unit', sa.String(length=10), nullable=True))
        batch_op.add_column(sa.Column('alt_per', sa.String(length=20), nullable=True))
        batch_op.add_column(sa.Column('alt_price_paise', sa.Integer(), nullable=True))

    with op.batch_alter_table('stock_batches', schema=None) as batch_op:
        batch_op.add_column(sa.Column('sell_alt_paise', sa.Integer(), nullable=True))



def downgrade() -> None:
    with op.batch_alter_table('stock_batches', schema=None) as batch_op:
        batch_op.drop_column('sell_alt_paise')

    with op.batch_alter_table('items', schema=None) as batch_op:
        batch_op.drop_column('alt_price_paise')
        batch_op.drop_column('alt_per')
        batch_op.drop_column('alt_unit')

