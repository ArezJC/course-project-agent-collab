from alembic import context
from sqlalchemy import create_engine, pool

from app.config import app_environment, database_url

database = database_url(app_environment())
if context.is_offline_mode():
    context.configure(url=database, literal_binds=True)
    with context.begin_transaction():
        context.run_migrations()
else:
    engine = create_engine(database, poolclass=pool.NullPool)
    with engine.connect() as connection:
        context.configure(connection=connection)
        with context.begin_transaction():
            context.run_migrations()
