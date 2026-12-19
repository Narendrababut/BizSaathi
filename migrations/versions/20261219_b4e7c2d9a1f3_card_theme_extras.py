"""card theme and extras: colour theme, Pay by UPI switch, public email and website on the visiting card

Revision ID: b4e7c2d9a1f3
Revises: 9289fc4c714a
Create Date: 2026-12-19 10:00:00
"""

import sqlalchemy as sa
from alembic import op

revision = 'b4e7c2d9a1f3'
down_revision = '9289fc4c714a'
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table('businesses', schema=None) as batch_op:
        batch_op.add_column(sa.Column('card_theme', sa.String(length=12), nullable=True))
        batch_op.add_column(sa.Column('card_pay', sa.Boolean(), server_default=sa.false(), nullable=False))
        batch_op.add_column(sa.Column('card_email', sa.String(length=254), nullable=True))
        batch_op.add_column(sa.Column('card_website', sa.String(length=300), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table('businesses', schema=None) as batch_op:
        batch_op.drop_column('card_website')
        batch_op.drop_column('card_email')
        batch_op.drop_column('card_pay')
        batch_op.drop_column('card_theme')
