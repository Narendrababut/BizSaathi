"""bill format (size + style)

Revision ID: b3f7d2e914a6
Revises: 8e4c2a91b7d3
Create Date: 2026-12-16 23:10:00
"""

import sqlalchemy as sa
from alembic import op

revision = 'b3f7d2e914a6'
down_revision = '8e4c2a91b7d3'
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table('businesses', schema=None) as batch_op:
        batch_op.add_column(sa.Column('bill_size', sa.String(length=4), nullable=True))
        batch_op.add_column(sa.Column('bill_style', sa.String(length=6), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table('businesses', schema=None) as batch_op:
        batch_op.drop_column('bill_style')
        batch_op.drop_column('bill_size')
