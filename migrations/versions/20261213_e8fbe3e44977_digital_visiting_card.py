"""digital visiting card

Revision ID: e8fbe3e44977
Revises: c9b991ca7493
Create Date: 2026-12-13 11:17:49.897949
"""

import sqlalchemy as sa
from alembic import op

revision = 'e8fbe3e44977'
down_revision = 'c9b991ca7493'
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table('businesses', schema=None) as batch_op:
        batch_op.add_column(sa.Column('card_on', sa.Boolean(), server_default=sa.false(), nullable=False))
        batch_op.add_column(sa.Column('card_phone', sa.String(length=20), nullable=True))
        batch_op.add_column(sa.Column('card_tagline', sa.String(length=120), nullable=True))
        batch_op.add_column(sa.Column('card_hours', sa.String(length=80), nullable=True))
        batch_op.add_column(sa.Column('card_map_url', sa.String(length=300), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table('businesses', schema=None) as batch_op:
        batch_op.drop_column('card_map_url')
        batch_op.drop_column('card_hours')
        batch_op.drop_column('card_tagline')
        batch_op.drop_column('card_phone')
        batch_op.drop_column('card_on')
