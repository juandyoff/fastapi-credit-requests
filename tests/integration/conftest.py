import os
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, text
from testcontainers.community.postgres import PostgresContainer

ROOT = Path(__file__).parents[2]


@pytest.fixture(scope="session")
def alembic_config():
    return Config(ROOT / "alembic.ini")


@pytest.fixture(scope="session")
def database_url(alembic_config):
    with PostgresContainer("postgres:17-alpine", driver="psycopg") as postgres:
        os.environ["DATABASE_URL"] = postgres.get_connection_url()
        command.upgrade(alembic_config, "head")
        yield os.environ["DATABASE_URL"]


@pytest.fixture
def engine(database_url):
    engine = create_engine(database_url)
    yield engine
    with engine.begin() as connection:
        # The audit trail refuses TRUNCATE, so its trigger is switched off for this transaction.
        connection.execute(text("SET LOCAL session_replication_role = replica"))
        connection.execute(text("TRUNCATE credit_request_event, credit_request RESTART IDENTITY"))
    engine.dispose()
