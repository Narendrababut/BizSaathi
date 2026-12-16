"""receipt paper width

Revision ID: 8e4c2a91b7d3
Revises: 5b1e9c3a7f20
Create Date: 2026-12-16 17:30:00
"""

import sqlalchemy as sa
from alembic import op

revision = '8e4c2a91b7d3'
down_revision = '5b1e9c3a7f20'
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table('businesses', schema=None) as batch_op:
        batch_op.add_column(sa.Column('receipt_width', sa.Integer(), server_default='58', nullable=False))


def downgrade() -> None:
    with op.batch_alter_table('businesses', schema=None) as batch_op:
        batch_op.drop_column('receipt_width')
