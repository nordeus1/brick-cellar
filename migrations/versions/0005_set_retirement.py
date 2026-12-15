"""retirement dates for sets

Revision ID: 0005
Revises: 0004
"""
from alembic import op
import sqlalchemy as sa

revision = '0005'
down_revision = '0004'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table('set_retirement',
                    sa.Column('set_num', sa.String(), nullable=False),
                    sa.Column('retiring_on', sa.Date(), nullable=True),
                    sa.Column('note', sa.String(), nullable=True),
                    sa.PrimaryKeyConstraint('set_num'))


def downgrade():
    op.drop_table('set_retirement')
