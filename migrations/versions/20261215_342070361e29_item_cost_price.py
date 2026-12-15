"""item cost price

Revision ID: 342070361e29
Revises: 76dd11e7067e
Create Date: 2026-12-15 17:37:53.257162
"""

import sqlalchemy as sa
from alembic import op

revision = '342070361e29'
down_revision = '76dd11e7067e'
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table('items', schema=None) as batch_op:
        batch_op.add_column(sa.Column('cost_paise', sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column('cost_incl_gst', sa.Boolean(), server_default=sa.false(), nullable=False))


def downgrade() -> None:
    with op.batch_alter_table('items', schema=None) as batch_op:
        batch_op.drop_column('cost_incl_gst')
        batch_op.drop_column('cost_paise')
