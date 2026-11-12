"""tesisler ve kurmaylar

Revision ID: 0002
Revises: 0001
"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa

revision: str = '0002'
down_revision: Union[str, Sequence[str], None] = '0001'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table('club_infra', sa.Column('club_id', sa.Integer(), sa.ForeignKey('clubs.id'), primary_key=True),
                    sa.Column('training', sa.Integer(), nullable=False), sa.Column('medical', sa.Integer(), nullable=False), sa.Column('stadium', sa.Integer(), nullable=False))
    op.create_table('staff', sa.Column('id', sa.Integer(), primary_key=True), sa.Column('club_id', sa.Integer(), sa.ForeignKey('clubs.id'), nullable=False),
                    sa.Column('role', sa.String(12), nullable=False), sa.Column('name', sa.String(64), nullable=False), sa.Column('quality', sa.Integer(), nullable=False),
                    sa.Column('wage', sa.Float(), nullable=False), sa.UniqueConstraint('club_id', 'role'))
    op.create_index('ix_staff_club_id', 'staff', ['club_id'])


def downgrade() -> None:
    op.drop_index('ix_staff_club_id', table_name='staff'); op.drop_table('staff'); op.drop_table('club_infra')
