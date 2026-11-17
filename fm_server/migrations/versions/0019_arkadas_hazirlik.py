"""arkadas listesi + hazirlik maci meydan okumasi

Revision ID: 0019
Revises: 0018
"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa

revision: str = '0019'
down_revision: Union[str, Sequence[str], None] = '0018'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table('friendships', sa.Column('id', sa.Integer, primary_key=True), sa.Column('user_id', sa.Integer, nullable=False, index=True),
                    sa.Column('club_id', sa.Integer, nullable=False, index=True), sa.Column('created_at', sa.DateTime, nullable=False))
    op.create_table('friendly_challenges', sa.Column('id', sa.Integer, primary_key=True), sa.Column('from_club_id', sa.Integer, nullable=False, index=True),
                    sa.Column('to_club_id', sa.Integer, nullable=False, index=True), sa.Column('status', sa.String(10), nullable=False, server_default='pending'),
                    sa.Column('match_id', sa.Integer, nullable=True), sa.Column('created_at', sa.DateTime, nullable=False))


def downgrade() -> None:
    op.drop_table('friendly_challenges'); op.drop_table('friendships')
