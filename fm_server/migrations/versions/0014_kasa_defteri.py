"""kasa defteri

Revision ID: 0014
Revises: 0013
"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa

revision: str = '0014'
down_revision: Union[str, Sequence[str], None] = '0013'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table('finance_entries', sa.Column('id', sa.Integer, primary_key=True), sa.Column('club_id', sa.Integer, sa.ForeignKey('clubs.id'), nullable=False, index=True),
                    sa.Column('season', sa.Integer, nullable=False, server_default='1'), sa.Column('category', sa.String(16), nullable=False, server_default='other'),
                    sa.Column('amount', sa.Float, nullable=False, server_default='0'), sa.Column('balance_after', sa.Float, nullable=False, server_default='0'),
                    sa.Column('created_at', sa.DateTime, nullable=False))


def downgrade() -> None:
    op.drop_table('finance_entries')
