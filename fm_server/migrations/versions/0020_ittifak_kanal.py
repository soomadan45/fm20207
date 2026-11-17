"""genel/ittifak sohbeti, duyuru, ittifaklar

Revision ID: 0020
Revises: 0019
"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa

revision: str = '0020'
down_revision: Union[str, Sequence[str], None] = '0019'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table('channel_messages', sa.Column('id', sa.Integer, primary_key=True), sa.Column('channel', sa.String(12), nullable=False, index=True),
                    sa.Column('user_id', sa.Integer, nullable=False, index=True), sa.Column('club_id', sa.Integer, nullable=True), sa.Column('club_name', sa.String(64), nullable=False),
                    sa.Column('text', sa.String(200), nullable=False), sa.Column('hidden', sa.Boolean, nullable=False, server_default=sa.false()), sa.Column('created_at', sa.DateTime, nullable=False))
    op.create_table('alliances', sa.Column('id', sa.Integer, primary_key=True), sa.Column('name', sa.String(24), nullable=False, unique=True),
                    sa.Column('leader_club_id', sa.Integer, nullable=False), sa.Column('created_at', sa.DateTime, nullable=False))
    op.create_table('alliance_members', sa.Column('id', sa.Integer, primary_key=True), sa.Column('alliance_id', sa.Integer, nullable=False, index=True),
                    sa.Column('club_id', sa.Integer, nullable=False, unique=True), sa.Column('joined_at', sa.DateTime, nullable=False))


def downgrade() -> None:
    op.drop_table('alliance_members'); op.drop_table('alliances'); op.drop_table('channel_messages')
