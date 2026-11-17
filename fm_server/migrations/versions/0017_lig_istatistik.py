"""lig ici oyuncu istatistikleri

Revision ID: 0017
Revises: 0016
"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa

revision: str = '0017'
down_revision: Union[str, Sequence[str], None] = '0016'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table('league_stats', sa.Column('id', sa.Integer, primary_key=True), sa.Column('league_id', sa.Integer, nullable=False, index=True),
                    sa.Column('season', sa.Integer, nullable=False), sa.Column('player_id', sa.Integer, nullable=False), sa.Column('player_name', sa.String(64), nullable=False),
                    sa.Column('position', sa.String(3), nullable=False, server_default='MID'), sa.Column('club_id', sa.Integer, nullable=False), sa.Column('club_name', sa.String(64), nullable=False),
                    *[sa.Column(c, sa.Integer, nullable=False, server_default='0') for c in ('apps', 'goals', 'assists', 'saves', 'clean_sheets', 'yellow', 'red')],
                    sa.UniqueConstraint('league_id', 'season', 'player_id', name='uq_league_stat'))


def downgrade() -> None:
    op.drop_table('league_stats')
