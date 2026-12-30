"""The tests need a Postgres with pgvector (docker compose up -d) and use a database of their own."""

import os

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session

from karl import db
from karl.answer import Engine
from karl.config import Settings
from karl.models import Base
from karl.seed import seed

URL = make_url(
    os.environ.get("KARL_TEST_DATABASE_URL", "postgresql+psycopg://karl:karl@localhost:5432/karl_test")
)


@pytest.fixture(scope="session")
def database():
    admin = create_engine(URL.set(database="postgres"), isolation_level="AUTOCOMMIT")
    with admin.connect() as c:
        if not c.scalar(text("SELECT 1 FROM pg_database WHERE datname = :n"), {"n": URL.database}):
            c.execute(text(f'CREATE DATABASE "{URL.database}"'))
    e = create_engine(URL)
    Base.metadata.drop_all(e)
    db.create_schema(e)
    with Session(e) as s, s.begin():
        seed(s, Settings().demo_dir / "data.yaml")
    return e


@pytest.fixture
def s(database):
    """A session whose changes are taken back after the test."""
    with database.connect() as c:
        t = c.begin()
        yield Session(c, join_transaction_mode="create_savepoint")
        t.rollback()


@pytest.fixture
def settings():
    return Settings(_env_file=None, anthropic_api_key=None, owner_token="owner-token-for-the-tests")


@pytest.fixture
def engine(settings, database, monkeypatch):
    monkeypatch.setattr(db, "engine", lambda: database)
    return Engine(settings)
