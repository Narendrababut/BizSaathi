"""stock counts (set stock to what is on the shelf) + reason on a deleted purchase

Revision ID: 6d1a4c8e2f90
Revises: b3f7d2e914a6
Create Date: 2026-12-17 01:00:00
"""

import sqlalchemy as sa
from alembic import op

import app.models

revision = '6d1a4c8e2f90'
down_revision = 'b3f7d2e914a6'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        'stock_counts',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('business_id', sa.Integer(), nullable=False),
        sa.Column('on', sa.Date(), nullable=False),
        sa.Column('note', sa.String(length=200), nullable=True),
        sa.Column('lines', sa.JSON(), nullable=False),
        sa.Column('actor', sa.String(length=40), nullable=False),
        sa.Column('cancelled_at', app.models.UTCDateTime(), nullable=True),
        sa.Column('created_at', app.models.UTCDateTime(), nullable=False),
        sa.ForeignKeyConstraint(['business_id'], ['businesses.id'], ),
        sa.PrimaryKeyConstraint('id'),
    )
    with op.batch_alter_table('stock_counts', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_stock_counts_business_id'), ['business_id'], unique=False)
    with op.batch_alter_table('stock_moves', schema=None) as batch_op:
        batch_op.add_column(sa.Column('count_id', sa.Integer(), nullable=True))
        batch_op.create_index(batch_op.f('ix_stock_moves_count_id'), ['count_id'], unique=False)
        batch_op.create_foreign_key('fk_stock_moves_count_id', 'stock_counts', ['count_id'], ['id'])
    with op.batch_alter_table('purchase_bills', schema=None) as batch_op:
        batch_op.add_column(sa.Column('cancel_reason', sa.String(length=200), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table('purchase_bills', schema=None) as batch_op:
        batch_op.drop_column('cancel_reason')
    with op.batch_alter_table('stock_moves', schema=None) as batch_op:
        batch_op.drop_constraint('fk_stock_moves_count_id', type_='foreignkey')
        batch_op.drop_index(batch_op.f('ix_stock_moves_count_id'))
        batch_op.drop_column('count_id')
    with op.batch_alter_table('stock_counts', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_stock_counts_business_id'))
    op.drop_table('stock_counts')
