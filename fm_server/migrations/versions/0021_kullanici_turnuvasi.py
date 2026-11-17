"""kullanici turnuvalari

Revision ID: 0021
Revises: 0020
"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa

revision: str = '0021'
down_revision: Union[str, Sequence[str], None] = '0020'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table('user_tournaments', sa.Column('id', sa.Integer, primary_key=True), sa.Column('name', sa.String(32), nullable=False),
                    sa.Column('creator_club_id', sa.Integer, nullable=False, index=True), sa.Column('size', sa.Integer, nullable=False),
                    sa.Column('status', sa.String(10), nullable=False, server_default='open'), sa.Column('round', sa.Integer, nullable=False, server_default='0'),
                    sa.Column('champion_club_id', sa.Integer, nullable=True), sa.Column('created_at', sa.DateTime, nullable=False))
    op.create_table('tournament_entries', sa.Column('id', sa.Integer, primary_key=True), sa.Column('tournament_id', sa.Integer, nullable=False, index=True),
                    sa.Column('club_id', sa.Integer, nullable=False, index=True), sa.Column('out_round', sa.Integer, nullable=True))
    op.create_table('tournament_matches', sa.Column('id', sa.Integer, primary_key=True), sa.Column('tournament_id', sa.Integer, nullable=False, index=True),
                    sa.Column('match_id', sa.Integer, nullable=False, unique=True), sa.Column('round', sa.Integer, nullable=False),
                    sa.Column('winner_club_id', sa.Integer, nullable=True))


def downgrade() -> None:
    op.drop_table('tournament_matches'); op.drop_table('tournament_entries'); op.drop_table('user_tournaments')
