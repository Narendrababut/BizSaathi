"""shop places for stock

Revision ID: 154ddb3c6578
Revises: 6b9da2d04152
Create Date: 2026-12-15 18:49:32.141071
"""

import sqlalchemy as sa
from alembic import op

import app.models

revision = '154ddb3c6578'
down_revision = '6b9da2d04152'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table('shop_places',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('business_id', sa.Integer(), nullable=False),
    sa.Column('name', sa.String(length=60), nullable=False),
    sa.Column('note', sa.String(length=200), nullable=True),
    sa.Column('photo_id', sa.Integer(), nullable=True),
    sa.Column('created_at', app.models.UTCDateTime(), nullable=False),
    sa.ForeignKeyConstraint(['business_id'], ['businesses.id'], ),
    sa.ForeignKeyConstraint(['photo_id'], ['media_assets.id'], ),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('business_id', 'name')
    )
    with op.batch_alter_table('shop_places', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_shop_places_business_id'), ['business_id'], unique=False)

    with op.batch_alter_table('items', schema=None) as batch_op:
        batch_op.add_column(sa.Column('place_id', sa.Integer(), nullable=True))
        batch_op.create_index(batch_op.f('ix_items_place_id'), ['place_id'], unique=False)
        batch_op.create_foreign_key('fk_items_place_id', 'shop_places', ['place_id'], ['id'])



def downgrade() -> None:
    with op.batch_alter_table('items', schema=None) as batch_op:
        batch_op.drop_constraint('fk_items_place_id', type_='foreignkey')
        batch_op.drop_index(batch_op.f('ix_items_place_id'))
        batch_op.drop_column('place_id')

    with op.batch_alter_table('shop_places', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_shop_places_business_id'))

    op.drop_table('shop_places')
