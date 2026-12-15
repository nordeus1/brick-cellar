"""Brickset/BrickEconomy extra data and deal feed items

Revision ID: 0006
Revises: 0005
"""
from alembic import op
import sqlalchemy as sa

revision = '0006'
down_revision = '0005'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table('set_extra',
                    sa.Column('set_num', sa.String(), nullable=False),
                    sa.Column('brickset_at', sa.DateTime()), sa.Column('ean', sa.String()),
                    sa.Column('rating', sa.Float()), sa.Column('instructions', sa.Integer()),
                    sa.Column('first_date', sa.Date()), sa.Column('exit_date', sa.Date()),
                    sa.Column('retail_price', sa.Float()), sa.Column('retail_currency', sa.String()),
                    sa.Column('economy_at', sa.DateTime()), sa.Column('eco_value', sa.Float()),
                    sa.Column('eco_retail', sa.Float()), sa.Column('eco_growth', sa.Float()),
                    sa.Column('eco_retired', sa.String()), sa.Column('eco_raw', sa.String()),
                    sa.PrimaryKeyConstraint('set_num'))
    op.create_table('deal_items',
                    sa.Column('id', sa.Integer(), nullable=False),
                    sa.Column('source', sa.String(), nullable=False), sa.Column('guid', sa.String(), nullable=False),
                    sa.Column('title', sa.String(), nullable=False), sa.Column('url', sa.String(), nullable=False),
                    sa.Column('published', sa.DateTime()), sa.Column('set_num', sa.String()),
                    sa.Column('price_text', sa.String()), sa.Column('fetched_at', sa.DateTime(), nullable=False),
                    sa.PrimaryKeyConstraint('id'), sa.UniqueConstraint('guid'))
    op.create_index('ix_deal_items_published', 'deal_items', ['published'])


def downgrade():
    op.drop_index('ix_deal_items_published', table_name='deal_items')
    op.drop_table('deal_items')
    op.drop_table('set_extra')
