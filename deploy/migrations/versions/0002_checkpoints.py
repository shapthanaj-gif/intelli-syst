"""Add persistent phase checkpoints to existing installations."""
from alembic import op
from app.database.models import ResearchCheckpointRow
revision='0002_checkpoints'
down_revision='0001_initial'
branch_labels=None
depends_on=None

def upgrade():
    ResearchCheckpointRow.__table__.create(op.get_bind(),checkfirst=True)

def downgrade():
    raise RuntimeError('Checkpoint removal destroys recovery state; restore a backup instead.')
