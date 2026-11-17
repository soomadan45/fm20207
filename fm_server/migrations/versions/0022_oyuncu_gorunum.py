"""oyuncu gorunum veritabani

Revision ID: 0022
Revises: 0021
"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa

revision: str = '0022'
down_revision: Union[str, Sequence[str], None] = '0021'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table('player_looks', sa.Column('player_id', sa.Integer, primary_key=True), sa.Column('look', sa.JSON, nullable=False),
                    sa.Column('prompt', sa.String(600), nullable=False, server_default=''), sa.Column('photo', sa.String(300), nullable=True))


def downgrade() -> None:
    op.drop_table('player_looks')
