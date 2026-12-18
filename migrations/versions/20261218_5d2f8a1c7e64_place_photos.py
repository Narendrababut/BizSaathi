"""place photos: every picture of a place (video frames too)

Revision ID: 5d2f8a1c7e64
Revises: 6bcd0593a7cd
Create Date: 2026-12-18 15:00:00
"""

import sqlalchemy as sa
from alembic import op

revision = '5d2f8a1c7e64'
down_revision = '6bcd0593a7cd'
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table('shop_places', schema=None) as batch_op:
        batch_op.add_column(sa.Column('photo_ids', sa.JSON(), nullable=True))
        batch_op.add_column(sa.Column('from_video', sa.Boolean(), server_default=sa.false(), nullable=False))


def downgrade() -> None:
    with op.batch_alter_table('shop_places', schema=None) as batch_op:
        batch_op.drop_column('from_video')
        batch_op.drop_column('photo_ids')
