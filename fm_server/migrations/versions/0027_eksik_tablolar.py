"""game_state ve player_seasons tablolari (modelde vardi, gocte eksikti)

Revision ID: 0027
Revises: 0026
"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa

revision: str = '0027'
down_revision: Union[str, Sequence[str], None] = '0026'
branch_labels = None
depends_on = None


def upgrade() -> None:
    insp = sa.inspect(op.get_bind()); have = set(insp.get_table_names())          # create_all ile olusmus veritabanlarinda tekrar olusturma
    if 'game_state' not in have:
        op.create_table('game_state', sa.Column('key', sa.String(32), primary_key=True), sa.Column('value', sa.JSON, nullable=False))
    if 'player_seasons' not in have:
        op.create_table('player_seasons', sa.Column('id', sa.Integer, primary_key=True), sa.Column('player_id', sa.Integer, nullable=False), sa.Column('season', sa.Integer, nullable=False),
                        sa.Column('club_id', sa.Integer, nullable=False), sa.Column('club_name', sa.String(64), nullable=False), sa.Column('apps', sa.Integer, nullable=False),
                        sa.Column('goals', sa.Integer, nullable=False), sa.Column('assists', sa.Integer, nullable=False), sa.UniqueConstraint('player_id', 'season', 'club_id'))
        op.create_index('ix_player_seasons_player_id', 'player_seasons', ['player_id'])


def downgrade() -> None:
    op.drop_table('player_seasons')
    op.drop_table('game_state')
