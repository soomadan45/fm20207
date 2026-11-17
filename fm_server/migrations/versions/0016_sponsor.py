"""sponsor anlasmalari

Revision ID: 0016
Revises: 0015
"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa

revision: str = '0016'
down_revision: Union[str, Sequence[str], None] = '0015'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table('sponsor_deals', sa.Column('id', sa.Integer, primary_key=True), sa.Column('club_id', sa.Integer, sa.ForeignKey('clubs.id'), nullable=False, index=True),
                    sa.Column('kind', sa.String(8), nullable=False, server_default='fixed'), sa.Column('season_from', sa.Integer, nullable=False, server_default='1'),
                    sa.Column('seasons', sa.Integer, nullable=False, server_default='1'), sa.Column('fixed', sa.Float, nullable=False, server_default='1'), sa.Column('win', sa.Float, nullable=False, server_default='0'))


def downgrade() -> None:
    op.drop_table('sponsor_deals')
