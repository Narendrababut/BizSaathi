"""price batches and item pictures

Revision ID: 3cfaa380e666
Revises: 297de8a46f3e
Create Date: 2026-12-16 06:18:01.385693
"""

import sqlalchemy as sa
from alembic import op

import app.models

revision = '3cfaa380e666'
down_revision = '297de8a46f3e'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table('stock_batches',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('business_id', sa.Integer(), nullable=False),
    sa.Column('item_id', sa.Integer(), nullable=False),
    sa.Column('cost_paise', sa.Integer(), nullable=False),
    sa.Column('cost_incl_gst', sa.Boolean(), server_default=sa.text('0'), nullable=False),
    sa.Column('sell_paise', sa.Integer(), nullable=True),
    sa.Column('first_on', sa.Date(), nullable=False),
    sa.Column('created_at', app.models.UTCDateTime(), nullable=False),
    sa.ForeignKeyConstraint(['business_id'], ['businesses.id'], ),
    sa.ForeignKeyConstraint(['item_id'], ['items.id'], ),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('stock_batches', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_stock_batches_business_id'), ['business_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_stock_batches_item_id'), ['item_id'], unique=False)

    with op.batch_alter_table('items', schema=None) as batch_op:
        batch_op.add_column(sa.Column('photo_id', sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column('photo_src', sa.String(length=8), nullable=True))
        batch_op.create_foreign_key('fk_items_photo_id', 'media_assets', ['photo_id'], ['id'])

    with op.batch_alter_table('stock_moves', schema=None) as batch_op:
        batch_op.add_column(sa.Column('batch_id', sa.Integer(), nullable=True))
        batch_op.create_index(batch_op.f('ix_stock_moves_batch_id'), ['batch_id'], unique=False)
        batch_op.create_foreign_key('fk_stock_moves_batch_id', 'stock_batches', ['batch_id'], ['id'])



def downgrade() -> None:
    with op.batch_alter_table('stock_moves', schema=None) as batch_op:
        batch_op.drop_constraint('fk_stock_moves_batch_id', type_='foreignkey')
        batch_op.drop_index(batch_op.f('ix_stock_moves_batch_id'))
        batch_op.drop_column('batch_id')

    with op.batch_alter_table('items', schema=None) as batch_op:
        batch_op.drop_constraint('fk_items_photo_id', type_='foreignkey')
        batch_op.drop_column('photo_src')
        batch_op.drop_column('photo_id')

    with op.batch_alter_table('stock_batches', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_stock_batches_item_id'))
        batch_op.drop_index(batch_op.f('ix_stock_batches_business_id'))

    op.drop_table('stock_batches')
