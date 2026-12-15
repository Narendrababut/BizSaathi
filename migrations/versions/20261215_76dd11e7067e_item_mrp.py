"""item mrp

Revision ID: 76dd11e7067e
Revises: e8fbe3e44977
Create Date: 2026-12-15 10:16:16.095656
"""

import sqlalchemy as sa
from alembic import op

revision = '76dd11e7067e'
down_revision = 'e8fbe3e44977'
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table('items', schema=None) as batch_op:
        batch_op.add_column(sa.Column('mrp_paise', sa.Integer(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table('items', schema=None) as batch_op:
        batch_op.drop_column('mrp_paise')
