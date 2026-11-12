"""hakem ve disiplin

Revision ID: 0005
Revises: 0004
"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa

revision: str = '0005'
down_revision: Union[str, Sequence[str], None] = '0004'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table('player_discipline', sa.Column('player_id', sa.Integer(), sa.ForeignKey('players.id'), primary_key=True),
                    sa.Column('yellows', sa.Integer(), nullable=False), sa.Column('ban', sa.Integer(), nullable=False))


def downgrade() -> None:
    op.drop_table('player_discipline')
