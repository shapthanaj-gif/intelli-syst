from alembic import context
from sqlalchemy import create_engine,pool
from app.config.settings import get_settings
from app.database.models import Base

def offline():
    context.configure(url=get_settings().database_url,target_metadata=Base.metadata,literal_binds=True,dialect_opts={'paramstyle':'named'})
    with context.begin_transaction():context.run_migrations()
def online():
    eng=create_engine(get_settings().database_url,poolclass=pool.NullPool)
    with eng.connect() as conn:
        context.configure(connection=conn,target_metadata=Base.metadata)
        with context.begin_transaction():context.run_migrations()
if context.is_offline_mode():offline()
else:online()
