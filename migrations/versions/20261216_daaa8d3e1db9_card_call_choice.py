"""card call choice

Revision ID: daaa8d3e1db9
Revises: 2c5ff1d1d712
Create Date: 2026-12-16 09:38:58.769288
"""

import sqlalchemy as sa
from alembic import op

revision = 'daaa8d3e1db9'
down_revision = '2c5ff1d1d712'
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table('businesses', schema=None) as batch_op:
        batch_op.add_column(sa.Column('card_phone_calls', sa.Boolean(), server_default=sa.true(), nullable=False))
        batch_op.add_column(sa.Column('card_order_calls', sa.Boolean(), server_default=sa.false(), nullable=False))


def downgrade() -> None:
    with op.batch_alter_table('businesses', schema=None) as batch_op:
        batch_op.drop_column('card_order_calls')
        batch_op.drop_column('card_phone_calls')
