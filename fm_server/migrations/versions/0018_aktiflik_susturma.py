"""son gorulme + sohbet susturma

Revision ID: 0018
Revises: 0017
"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa

revision: str = '0018'
down_revision: Union[str, Sequence[str], None] = '0017'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table('user_activity', sa.Column('user_id', sa.Integer, primary_key=True), sa.Column('last_seen', sa.DateTime, nullable=False))
    op.create_table('chat_mutes', sa.Column('id', sa.Integer, primary_key=True), sa.Column('user_id', sa.Integer, nullable=False, index=True),
                    sa.Column('until', sa.DateTime, nullable=False), sa.Column('reason', sa.String(120), nullable=False, server_default=''), sa.Column('created_at', sa.DateTime, nullable=False))


def downgrade() -> None:
    op.drop_table('chat_mutes'); op.drop_table('user_activity')
