"""kayitli taktik profilleri

Revision ID: 0011
Revises: 0010
"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa

revision: str = '0011'
down_revision: Union[str, Sequence[str], None] = '0010'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table('tactic_profiles', sa.Column('id', sa.Integer, primary_key=True), sa.Column('club_id', sa.Integer, nullable=False), sa.Column('slot', sa.Integer, nullable=False),
                    sa.Column('name', sa.String(24), nullable=False), sa.Column('data', sa.JSON, nullable=False), sa.UniqueConstraint('club_id', 'slot', name='uq_tactic_profile_slot'))
    op.create_index('ix_tactic_profiles_club_id', 'tactic_profiles', ['club_id'])


def downgrade() -> None:
    op.drop_table('tactic_profiles')
