"""transfer gecmisi

Revision ID: 0013
Revises: 0012
"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa

revision: str = '0013'
down_revision: Union[str, Sequence[str], None] = '0012'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table('transfer_records', sa.Column('id', sa.Integer, primary_key=True), sa.Column('club_id', sa.Integer, sa.ForeignKey('clubs.id'), nullable=False, index=True),
                    sa.Column('season', sa.Integer, nullable=False, server_default='1'), sa.Column('kind', sa.String(16), nullable=False),
                    sa.Column('player_id', sa.Integer, nullable=False, server_default='0'), sa.Column('player_name', sa.String(64), nullable=False, server_default=''),
                    sa.Column('position', sa.String(4), nullable=False, server_default=''), sa.Column('age', sa.Integer, nullable=False, server_default='0'),
                    sa.Column('other', sa.String(64), nullable=False, server_default=''), sa.Column('fee', sa.Float, nullable=False, server_default='0'),
                    sa.Column('wage', sa.Float, nullable=False, server_default='0'), sa.Column('created_at', sa.DateTime, nullable=False))


def downgrade() -> None:
    op.drop_table('transfer_records')
