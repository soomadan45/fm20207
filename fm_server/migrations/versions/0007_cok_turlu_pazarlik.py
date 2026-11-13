"""cok turlu pazarlik

Revision ID: 0007
Revises: 0006
"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa

revision: str = '0007'
down_revision: Union[str, Sequence[str], None] = '0006'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table('negotiations', sa.Column('id', sa.Integer, primary_key=True), sa.Column('club_id', sa.Integer, sa.ForeignKey('clubs.id'), nullable=False),
                    sa.Column('player_id', sa.Integer, nullable=False), sa.Column('season', sa.Integer, nullable=False), sa.Column('rounds', sa.Integer, nullable=False),
                    sa.Column('insults', sa.Integer, nullable=False), sa.Column('last_ask', sa.Float), sa.Column('status', sa.String(8), nullable=False),
                    sa.UniqueConstraint('club_id', 'player_id', 'season'))
    op.create_index('ix_negotiations_club_id', 'negotiations', ['club_id'])
    op.create_index('ix_negotiations_player_id', 'negotiations', ['player_id'])


def downgrade() -> None:
    op.drop_table('negotiations')
