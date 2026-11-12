"""taraftar/kaptan meta, lig sohbeti

Revision ID: 0004
Revises: 0003
"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa

revision: str = '0004'
down_revision: Union[str, Sequence[str], None] = '0003'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table('club_meta', sa.Column('club_id', sa.Integer(), sa.ForeignKey('clubs.id'), primary_key=True), sa.Column('captain_id', sa.Integer(), nullable=True),
                    sa.Column('ticket', sa.String(8), nullable=False), sa.Column('fan_sat', sa.Float(), nullable=False), sa.Column('fan_loyalty', sa.Float(), nullable=False), sa.Column('fan_interest', sa.Float(), nullable=False))
    op.create_table('chat_messages', sa.Column('id', sa.Integer(), primary_key=True), sa.Column('league_id', sa.Integer(), sa.ForeignKey('leagues.id'), nullable=False),
                    sa.Column('user_id', sa.Integer(), nullable=False), sa.Column('club_name', sa.String(64), nullable=False), sa.Column('text', sa.String(200), nullable=False),
                    sa.Column('hidden', sa.Boolean(), nullable=False), sa.Column('created_at', sa.DateTime(), nullable=False))
    op.create_index('ix_chat_messages_league_id', 'chat_messages', ['league_id']); op.create_index('ix_chat_messages_user_id', 'chat_messages', ['user_id'])
    op.create_table('chat_reports', sa.Column('id', sa.Integer(), primary_key=True), sa.Column('message_id', sa.Integer(), sa.ForeignKey('chat_messages.id'), nullable=False),
                    sa.Column('reporter_id', sa.Integer(), nullable=False), sa.Column('created_at', sa.DateTime(), nullable=False), sa.UniqueConstraint('message_id', 'reporter_id'))
    op.create_index('ix_chat_reports_message_id', 'chat_reports', ['message_id'])


def downgrade() -> None:
    op.drop_table('chat_reports'); op.drop_table('chat_messages'); op.drop_table('club_meta')
