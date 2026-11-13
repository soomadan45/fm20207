"""takas teklifi

Revision ID: 0009
Revises: 0008
"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa

revision: str = '0009'
down_revision: Union[str, Sequence[str], None] = '0008'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table('trade_offers', sa.Column('id', sa.Integer, primary_key=True), sa.Column('from_club', sa.Integer, nullable=False), sa.Column('to_club', sa.Integer, nullable=False),
                    sa.Column('give_id', sa.Integer), sa.Column('want_id', sa.Integer, nullable=False), sa.Column('cash', sa.Float, nullable=False), sa.Column('season', sa.Integer, nullable=False),
                    sa.Column('status', sa.String(10), nullable=False), sa.Column('created_at', sa.DateTime, nullable=False))
    op.create_index('ix_trade_offers_from_club', 'trade_offers', ['from_club'])
    op.create_index('ix_trade_offers_to_club', 'trade_offers', ['to_club'])


def downgrade() -> None:
    op.drop_table('trade_offers')
