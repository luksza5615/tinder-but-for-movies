"""Extend catalogue metadata and VOD

Revision ID: 002
Revises: 001
Create Date: 2026-12-21 14:48:38.980763

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '002'
down_revision: Union[str, Sequence[str], None] = '001'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table('vod_providers',
        sa.Column('id', sa.Integer(), autoincrement=False, nullable=False),
        sa.Column('name', sa.String(), nullable=False),
        sa.Column('logo_path', sa.String(), nullable=True),
        sa.PrimaryKeyConstraint('id')
    )
    op.create_table('catalogue_movie_origins',
        sa.Column('movie_id', sa.Integer(), nullable=False),
        sa.Column('country_code', sa.String(length=2), nullable=False),
        sa.ForeignKeyConstraint(['movie_id'], ['catalogue_movies.id'], ),
        sa.PrimaryKeyConstraint('movie_id', 'country_code')
    )
    op.create_table('catalogue_movie_vod_markets',
        sa.Column('movie_id', sa.Integer(), nullable=False),
        sa.Column('market', sa.String(length=2), nullable=False),
        sa.Column('checked_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('link', sa.String(), nullable=True),
        sa.ForeignKeyConstraint(['movie_id'], ['catalogue_movies.id'], ),
        sa.PrimaryKeyConstraint('movie_id', 'market')
    )
    op.create_table('catalogue_movie_vod_offers',
        sa.Column('movie_id', sa.Integer(), nullable=False),
        sa.Column('market', sa.String(length=2), nullable=False),
        sa.Column('provider_id', sa.Integer(), nullable=False),
        sa.Column('access_type', sa.String(length=16), nullable=False),
        sa.ForeignKeyConstraint(['movie_id', 'market'], ['catalogue_movie_vod_markets.movie_id', 'catalogue_movie_vod_markets.market'], ),
        sa.ForeignKeyConstraint(['provider_id'], ['vod_providers.id'], ),
        sa.PrimaryKeyConstraint('movie_id', 'market', 'provider_id', 'access_type')
    )
    op.add_column('catalogue_movies', sa.Column('title_pl', sa.String(), nullable=True))
    op.add_column('catalogue_movies', sa.Column('overview_pl', sa.String(), nullable=True))
    op.add_column('catalogue_movies', sa.Column('tagline_pl', sa.String(), nullable=True))
    op.add_column('catalogue_movies', sa.Column('metadata_checked_at', sa.DateTime(timezone=True), nullable=True))
    op.add_column('catalogue_movies', sa.Column('popularity_checked_at', sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column('catalogue_movies', 'popularity_checked_at')
    op.drop_column('catalogue_movies', 'metadata_checked_at')
    op.drop_column('catalogue_movies', 'tagline_pl')
    op.drop_column('catalogue_movies', 'overview_pl')
    op.drop_column('catalogue_movies', 'title_pl')
    op.drop_table('catalogue_movie_vod_offers')
    op.drop_table('catalogue_movie_vod_markets')
    op.drop_table('catalogue_movie_origins')
    op.drop_table('vod_providers')
