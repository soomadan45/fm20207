"""kulup ozel arma/forma tablosu

Revision ID: 0025
Revises: 0024
"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa

revision: str = '0025'
down_revision: Union[str, Sequence[str], None] = '0024'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table('club_styles', sa.Column('club_id', sa.Integer, sa.ForeignKey('clubs.id'), primary_key=True), sa.Column('hue1', sa.Integer, nullable=False, server_default='0'),
                    sa.Column('hue2', sa.Integer, nullable=False, server_default='0'), sa.Column('pattern', sa.Integer, nullable=False, server_default='0'), sa.Column('crest', sa.Integer, nullable=False, server_default='0'))


def downgrade() -> None:
    op.drop_table('club_styles')
