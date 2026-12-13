"""Initial six-phase schema. Intended for a new knowledge database, not legacy research.db."""
from alembic import op
from app.database.models import Base
revision='0001_initial'
down_revision=None
branch_labels=None
depends_on=None

def upgrade():
    bind=op.get_bind()
    Base.metadata.create_all(bind=bind)
    if bind.dialect.name=='postgresql':
        op.execute("CREATE INDEX IF NOT EXISTS ix_chunk_fts ON content_chunks USING gin (to_tsvector('simple',content))")
        op.execute("CREATE INDEX IF NOT EXISTS ix_chunk_vector_cos ON chunk_embeddings USING hnsw (embedding vector_cosine_ops)")

def downgrade():
    raise RuntimeError('Initial schema downgrade is destructive; use a verified backup/restore procedure.')
