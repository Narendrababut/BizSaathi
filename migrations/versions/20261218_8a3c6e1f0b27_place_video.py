"""place video: the small video of a place kept with its pictures

Revision ID: 8a3c6e1f0b27
Revises: 5d2f8a1c7e64
Create Date: 2026-12-18 16:00:00
"""

import sqlalchemy as sa
from alembic import op

revision = '8a3c6e1f0b27'
down_revision = '5d2f8a1c7e64'
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table('shop_places', schema=None) as batch_op:
        batch_op.add_column(sa.Column('video_id', sa.Integer(), nullable=True))
        batch_op.create_foreign_key('fk_shop_places_video_id', 'media_assets', ['video_id'], ['id'])


def downgrade() -> None:
    with op.batch_alter_table('shop_places', schema=None) as batch_op:
        batch_op.drop_constraint('fk_shop_places_video_id', type_='foreignkey')
        batch_op.drop_column('video_id')
