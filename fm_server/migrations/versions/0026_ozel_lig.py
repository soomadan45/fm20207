"""ozel lig (turnuva bicimi) tablosu

Revision ID: 0026
Revises: 0025
"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa

revision: str = '0026'
down_revision: Union[str, Sequence[str], None] = '0025'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table('tournament_formats', sa.Column('tournament_id', sa.Integer, primary_key=True), sa.Column('fmt', sa.String(10), nullable=False))


def downgrade() -> None:
    op.drop_table('tournament_formats')
