"""takim talimatlari

Revision ID: 0012
Revises: 0011
"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa

revision: str = '0012'
down_revision: Union[str, Sequence[str], None] = '0011'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table('team_instructions', sa.Column('club_id', sa.Integer, primary_key=True), sa.Column('tempo', sa.Integer, nullable=False, server_default='0'),
                    sa.Column('press', sa.Integer, nullable=False, server_default='0'), sa.Column('line', sa.Integer, nullable=False, server_default='0'),
                    sa.Column('passing', sa.Integer, nullable=False, server_default='0'))


def downgrade() -> None:
    op.drop_table('team_instructions')
