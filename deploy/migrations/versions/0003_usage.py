"""Persist conservative model token budget reservations across worker restarts."""
from alembic import op
from app.database.models import ResearchUsageRow
revision='0003_usage'
down_revision='0002_checkpoints'
branch_labels=None
depends_on=None

def upgrade():
    ResearchUsageRow.__table__.create(op.get_bind(),checkfirst=True)

def downgrade():
    raise RuntimeError('Usage history must not be removed by an automatic downgrade.')
