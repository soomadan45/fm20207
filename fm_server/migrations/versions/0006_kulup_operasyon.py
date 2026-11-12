"""yonetim hedefi, kredi, kiralik, vaat, scout raporu

Revision ID: 0006
Revises: 0005
"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa

revision: str = '0006'
down_revision: Union[str, Sequence[str], None] = '0005'
branch_labels = None
depends_on = None
I, F, S = sa.Integer, sa.Float, sa.String


def upgrade() -> None:
    op.create_table('board_goals', sa.Column('id', I, primary_key=True), sa.Column('club_id', I, sa.ForeignKey('clubs.id'), nullable=False), sa.Column('season', I, nullable=False),
                    sa.Column('target_rank', I, nullable=False), sa.Column('reward', F, nullable=False), sa.Column('status', S(8), nullable=False), sa.UniqueConstraint('club_id', 'season'))
    op.create_index('ix_board_goals_club_id', 'board_goals', ['club_id'])
    op.create_table('club_loans', sa.Column('id', I, primary_key=True), sa.Column('club_id', I, sa.ForeignKey('clubs.id'), nullable=False), sa.Column('principal', F, nullable=False),
                    sa.Column('remaining', F, nullable=False), sa.Column('per_match', F, nullable=False), sa.Column('status', S(8), nullable=False), sa.Column('created_at', sa.DateTime(), nullable=False))
    op.create_index('ix_club_loans_club_id', 'club_loans', ['club_id'])
    op.create_table('player_loans', sa.Column('id', I, primary_key=True), sa.Column('player_id', I, sa.ForeignKey('players.id'), nullable=False), sa.Column('owner_club_id', I, nullable=False),
                    sa.Column('to_club_id', I, nullable=False), sa.Column('season', I, nullable=False), sa.Column('fee', F, nullable=False), sa.Column('orig_wage', F, nullable=False),
                    sa.Column('orig_until', I, nullable=False), sa.Column('orig_role', S(10), nullable=False), sa.Column('status', S(8), nullable=False))
    op.create_index('ix_player_loans_player_id', 'player_loans', ['player_id']); op.create_index('ix_player_loans_to_club_id', 'player_loans', ['to_club_id'])
    op.create_table('player_promises', sa.Column('id', I, primary_key=True), sa.Column('player_id', I, sa.ForeignKey('players.id'), nullable=False), sa.Column('club_id', I, sa.ForeignKey('clubs.id'), nullable=False),
                    sa.Column('season', I, nullable=False), sa.Column('target', I, nullable=False), sa.Column('left', I, nullable=False), sa.Column('progress', I, nullable=False), sa.Column('status', S(8), nullable=False))
    op.create_index('ix_player_promises_player_id', 'player_promises', ['player_id']); op.create_index('ix_player_promises_club_id', 'player_promises', ['club_id'])
    op.create_table('scout_reports', sa.Column('id', I, primary_key=True), sa.Column('club_id', I, sa.ForeignKey('clubs.id'), nullable=False), sa.Column('player_id', I, nullable=False),
                    sa.Column('season', I, nullable=False), sa.Column('pot_lo', I, nullable=False), sa.Column('pot_hi', I, nullable=False), sa.UniqueConstraint('club_id', 'player_id'))
    op.create_index('ix_scout_reports_club_id', 'scout_reports', ['club_id']); op.create_index('ix_scout_reports_player_id', 'scout_reports', ['player_id'])


def downgrade() -> None:
    for t in ('scout_reports', 'player_promises', 'player_loans', 'club_loans', 'board_goals'):
        op.drop_table(t)
