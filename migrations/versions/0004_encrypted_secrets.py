"""encrypted API keys saved from the UI

Revision ID: 0004
Revises: 0003
"""
from alembic import op
import sqlalchemy as sa

revision = '0004'
down_revision = '0003'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table('secrets',
                    sa.Column('name', sa.String(), nullable=False),
                    sa.Column('salt', sa.String(), nullable=False),
                    sa.Column('token', sa.String(), nullable=False),
                    sa.Column('updated_at', sa.DateTime(), nullable=False),
                    sa.PrimaryKeyConstraint('name'))


def downgrade():
    op.drop_table('secrets')
