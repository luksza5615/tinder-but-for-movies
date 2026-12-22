"""Move TV metadata into relational tables, including specials and creators."""
from alembic import op
import sqlalchemy as sa

revision = "003"
down_revision = "002"


def upgrade():
    op.create_table(
        "series",
        sa.Column("movie_id", sa.Integer, sa.ForeignKey("catalogue_movies.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("number_of_seasons", sa.Integer, nullable=False),
        sa.Column("number_of_episodes", sa.Integer, nullable=False),
        sa.Column("last_air_date", sa.Date),
        sa.Column("status", sa.String, nullable=False),
        sa.Column("type", sa.String, nullable=False),
    )
    op.create_table(
        "seasons",
        sa.Column("series_id", sa.Integer, sa.ForeignKey("series.movie_id", ondelete="CASCADE"), primary_key=True),
        sa.Column("season_number", sa.Integer, primary_key=True),
        sa.Column("id", sa.Integer, nullable=False),
        sa.Column("name", sa.String, nullable=False),
        sa.Column("episode_count", sa.Integer, nullable=False),
        sa.Column("air_date", sa.Date),
        sa.Column("poster_path", sa.String),
    )
    op.create_table(
        "series_creators",
        sa.Column("series_id", sa.Integer, sa.ForeignKey("series.movie_id", ondelete="CASCADE"), primary_key=True),
        sa.Column("position", sa.Integer, primary_key=True),
        sa.Column("name", sa.String, nullable=False),
    )


def downgrade():
    op.execute("UPDATE catalogue_movies SET active = false WHERE id IN (SELECT movie_id FROM series)")
    op.drop_table("series_creators")
    op.drop_table("seasons")
    op.drop_table("series")
