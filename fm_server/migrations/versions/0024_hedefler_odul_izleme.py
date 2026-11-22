"""hedefler/oduller ve izleme listesi tablolari

Revision ID: 0024
Revises: 0023
"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa

revision: str = '0024'
down_revision: Union[str, Sequence[str], None] = '0023'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table('reward_claims', sa.Column('id', sa.Integer, primary_key=True), sa.Column('club_id', sa.Integer, sa.ForeignKey('clubs.id'), nullable=False, index=True),
                    sa.Column('key', sa.String(24), nullable=False), sa.Column('period', sa.String(24), nullable=False), sa.Column('amount', sa.Float, nullable=False, server_default='0'),
                    sa.Column('created_at', sa.DateTime, nullable=False), sa.UniqueConstraint('club_id', 'key', 'period'))
    op.create_table('watchlist', sa.Column('club_id', sa.Integer, sa.ForeignKey('clubs.id'), primary_key=True), sa.Column('player_id', sa.Integer, primary_key=True), sa.Column('created_at', sa.DateTime, nullable=False))


def downgrade() -> None:
    op.drop_table('watchlist'); op.drop_table('reward_claims')
