"""card group link

Revision ID: 7e3b5a9c1d42
Revises: 6d1a4c8e2f90
Create Date: 2026-12-17 03:00:00
"""

import sqlalchemy as sa
from alembic import op

revision = '7e3b5a9c1d42'
down_revision = '6d1a4c8e2f90'
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table('businesses', schema=None) as batch_op:
        batch_op.add_column(sa.Column('card_group_link', sa.String(length=300), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table('businesses', schema=None) as batch_op:
        batch_op.drop_column('card_group_link')
