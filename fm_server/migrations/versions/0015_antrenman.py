"""antrenman yuku ve gelisim gecmisi

Revision ID: 0015
Revises: 0014
"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa

revision: str = '0015'
down_revision: Union[str, Sequence[str], None] = '0014'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table('training_plans', sa.Column('club_id', sa.Integer, sa.ForeignKey('clubs.id'), primary_key=True), sa.Column('intensity', sa.String(8), nullable=False, server_default='normal'))
    op.create_table('player_dev_log', sa.Column('id', sa.Integer, primary_key=True), sa.Column('club_id', sa.Integer, sa.ForeignKey('clubs.id'), nullable=False, index=True),
                    sa.Column('player_id', sa.Integer, nullable=False, index=True), sa.Column('season', sa.Integer, nullable=False, server_default='1'), sa.Column('age', sa.Integer, nullable=False, server_default='0'),
                    sa.Column('ovr_before', sa.Float, nullable=False, server_default='0'), sa.Column('ovr_after', sa.Float, nullable=False, server_default='0'), sa.Column('changes', sa.JSON, nullable=False))


def downgrade() -> None:
    op.drop_table('player_dev_log')
    op.drop_table('training_plans')
