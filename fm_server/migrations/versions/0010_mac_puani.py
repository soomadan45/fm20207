"""oyuncu mac puani

Revision ID: 0010
Revises: 0009
"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa

revision: str = '0010'
down_revision: Union[str, Sequence[str], None] = '0009'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table('player_match_ratings', sa.Column('id', sa.Integer, primary_key=True), sa.Column('match_id', sa.Integer, nullable=False), sa.Column('player_id', sa.Integer, nullable=False),
                    sa.Column('club_id', sa.Integer, nullable=False), sa.Column('season', sa.Integer, nullable=False), sa.Column('rating', sa.Float, nullable=False), sa.Column('stats', sa.JSON, nullable=False),
                    sa.UniqueConstraint('match_id', 'player_id', name='uq_pmr_match_player'))
    op.create_index('ix_player_match_ratings_match_id', 'player_match_ratings', ['match_id'])
    op.create_index('ix_player_match_ratings_player_id', 'player_match_ratings', ['player_id'])


def downgrade() -> None:
    op.drop_table('player_match_ratings')
