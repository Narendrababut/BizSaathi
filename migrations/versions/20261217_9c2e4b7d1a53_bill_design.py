"""bill design

Revision ID: 9c2e4b7d1a53
Revises: 7e3b5a9c1d42
Create Date: 2026-12-17 14:00:00
"""

import sqlalchemy as sa
from alembic import op

revision = '9c2e4b7d1a53'
down_revision = '7e3b5a9c1d42'
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table('businesses', schema=None) as batch_op:
        batch_op.add_column(sa.Column('bill_design', sa.JSON(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table('businesses', schema=None) as batch_op:
        batch_op.drop_column('bill_design')
