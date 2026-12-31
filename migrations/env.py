import os

from alembic import context
from sqlalchemy import create_engine
from sqlmodel import SQLModel

import credit_requests.models  # noqa: F401  (registers the tables)

engine = create_engine(os.environ["DATABASE_URL"])
with engine.connect() as connection:
    context.configure(connection=connection, target_metadata=SQLModel.metadata)
    with context.begin_transaction():
        context.run_migrations()
engine.dispose()
