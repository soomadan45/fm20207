"""oyuncular arasi ozel mesaj

Revision ID: 0008
Revises: 0007
"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa

revision: str = '0008'
down_revision: Union[str, Sequence[str], None] = '0007'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table('direct_messages', sa.Column('id', sa.Integer, primary_key=True), sa.Column('from_user', sa.Integer, nullable=False), sa.Column('to_user', sa.Integer, nullable=False),
                    sa.Column('text', sa.String(300), nullable=False), sa.Column('read', sa.Boolean, nullable=False), sa.Column('hidden', sa.Boolean, nullable=False), sa.Column('created_at', sa.DateTime, nullable=False))
    op.create_index('ix_direct_messages_from_user', 'direct_messages', ['from_user'])
    op.create_index('ix_direct_messages_to_user', 'direct_messages', ['to_user'])
    op.create_table('dm_blocks', sa.Column('id', sa.Integer, primary_key=True), sa.Column('blocker', sa.Integer, nullable=False), sa.Column('blocked', sa.Integer, nullable=False), sa.UniqueConstraint('blocker', 'blocked'))
    op.create_index('ix_dm_blocks_blocker', 'dm_blocks', ['blocker'])


def downgrade() -> None:
    op.drop_table('dm_blocks')
    op.drop_table('direct_messages')
