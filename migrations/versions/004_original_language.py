"""Store the original TMDB language for movies and series."""
from alembic import op
import sqlalchemy as sa

revision = "004"
down_revision = "003"


def upgrade():
    op.add_column("catalogue_movies", sa.Column("original_language", sa.String(2), nullable=True))


def downgrade():
    op.drop_column("catalogue_movies", "original_language")
