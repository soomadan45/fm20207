"""dinamik olaylar

Revision ID: 0003
Revises: 0002
"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa

revision: str = '0003'
down_revision: Union[str, Sequence[str], None] = '0002'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table('club_events', sa.Column('id', sa.Integer(), primary_key=True), sa.Column('club_id', sa.Integer(), sa.ForeignKey('clubs.id'), nullable=False),
                    sa.Column('key', sa.String(24), nullable=False), sa.Column('status', sa.String(10), nullable=False),
                    sa.Column('created_at', sa.DateTime(), nullable=False), sa.Column('expires_at', sa.DateTime(), nullable=False),
                    sa.Column('season', sa.Integer(), nullable=False), sa.Column('params', sa.JSON(), nullable=False),
                    sa.Column('choice', sa.String(24), nullable=True), sa.Column('result', sa.String(300), nullable=True))
    op.create_index('ix_club_events_club_id', 'club_events', ['club_id'])


def downgrade() -> None:
    op.drop_index('ix_club_events_club_id', table_name='club_events'); op.drop_table('club_events')
