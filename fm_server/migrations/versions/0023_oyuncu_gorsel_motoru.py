"""oyuncu gorsel motoru manifest tablosu

Revision ID: 0023
Revises: 0022
"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa

revision: str = '0023'
down_revision: Union[str, Sequence[str], None] = '0022'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table('player_visuals', sa.Column('player_id', sa.Integer, primary_key=True), sa.Column('visual_version', sa.Integer, nullable=False, server_default='1'),
                    sa.Column('status', sa.String(12), nullable=False, server_default='draft'), sa.Column('manifest', sa.JSON, nullable=False))


def downgrade() -> None:
    op.drop_table('player_visuals')
