"""shop ai switch

Revision ID: 5b1e9c3a7f20
Revises: daaa8d3e1db9
Create Date: 2026-12-16 10:40:00
"""

import sqlalchemy as sa
from alembic import op

revision = '5b1e9c3a7f20'
down_revision = 'daaa8d3e1db9'
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Every shop starts with its AI features off; the owner switches them on in Settings.
    with op.batch_alter_table('businesses', schema=None) as batch_op:
        batch_op.add_column(sa.Column('ai_on', sa.Boolean(), server_default=sa.false(), nullable=False))


def downgrade() -> None:
    with op.batch_alter_table('businesses', schema=None) as batch_op:
        batch_op.drop_column('ai_on')
