"""Initial Frame schema

Revision ID: 001
Revises:
Create Date: 2026-12-21 14:48:14.924153

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '001'
down_revision: Union[str, Sequence[str], None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table('catalogue_movies',
        sa.Column('id', sa.Integer(), autoincrement=False, nullable=False),
        sa.Column('title', sa.String(), nullable=False),
        sa.Column('release_date', sa.Date(), nullable=True),
        sa.Column('rating', sa.Double(), nullable=False),
        sa.Column('vote_count', sa.Integer(), nullable=False),
        sa.Column('popularity', sa.Double(), nullable=False),
        sa.Column('runtime', sa.Integer(), nullable=True),
        sa.Column('overview', sa.String(), nullable=False),
        sa.Column('tagline', sa.String(), nullable=False),
        sa.Column('director', sa.String(), nullable=False),
        sa.Column('cast', sa.String(), nullable=False),
        sa.Column('poster_path', sa.String(), nullable=False),
        sa.Column('backdrop_path', sa.String(), nullable=False),
        sa.Column('active', sa.Boolean(), nullable=False),
        sa.Column('imported_at', sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint('id')
    )
    op.create_index('ix_catalogue_active_popularity', 'catalogue_movies', ['active', 'popularity', 'id'], unique=False)
    op.create_table('discovered_movies',
        sa.Column('id', sa.Integer(), autoincrement=False, nullable=False),
        sa.Column('card', sa.JSON(), nullable=False),
        sa.PrimaryKeyConstraint('id')
    )
    op.create_table('genres',
        sa.Column('id', sa.Integer(), autoincrement=False, nullable=False),
        sa.Column('name', sa.String(), nullable=False),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('name')
    )
    op.create_table('profiles',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('token_hash', sa.String(length=64), nullable=False),
        sa.Column('preferences', sa.JSON(), nullable=False),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('token_hash')
    )
    op.create_table('catalogue_movie_genres',
        sa.Column('movie_id', sa.Integer(), nullable=False),
        sa.Column('genre_id', sa.Integer(), nullable=False),
        sa.Column('position', sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(['genre_id'], ['genres.id'], ),
        sa.ForeignKeyConstraint(['movie_id'], ['catalogue_movies.id'], ),
        sa.PrimaryKeyConstraint('movie_id', 'genre_id')
    )
    op.create_index('ix_genre_movie', 'catalogue_movie_genres', ['genre_id', 'movie_id'], unique=False)
    op.create_table('vote_events',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('profile_id', sa.Integer(), nullable=False),
        sa.Column('movie_id', sa.Integer(), nullable=False),
        sa.Column('previous_action', sa.String(length=12), nullable=True),
        sa.ForeignKeyConstraint(['profile_id'], ['profiles.id'], ),
        sa.PrimaryKeyConstraint('id')
    )
    op.create_index(op.f('ix_vote_events_profile_id'), 'vote_events', ['profile_id'], unique=False)
    op.create_table('votes',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('profile_id', sa.Integer(), nullable=False),
        sa.Column('movie_id', sa.Integer(), nullable=False),
        sa.Column('action', sa.String(length=12), nullable=False),
        sa.ForeignKeyConstraint(['profile_id'], ['profiles.id'], ),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('profile_id', 'movie_id')
    )
    op.create_index(op.f('ix_votes_profile_id'), 'votes', ['profile_id'], unique=False)


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index(op.f('ix_votes_profile_id'), table_name='votes')
    op.drop_table('votes')
    op.drop_index(op.f('ix_vote_events_profile_id'), table_name='vote_events')
    op.drop_table('vote_events')
    op.drop_index('ix_genre_movie', table_name='catalogue_movie_genres')
    op.drop_table('catalogue_movie_genres')
    op.drop_table('profiles')
    op.drop_table('genres')
    op.drop_table('discovered_movies')
    op.drop_index('ix_catalogue_active_popularity', table_name='catalogue_movies')
    op.drop_table('catalogue_movies')
