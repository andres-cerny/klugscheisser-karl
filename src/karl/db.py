"""Engine, sessions and the one-step database setup."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from functools import lru_cache

from sqlalchemy import Engine, create_engine, text
from sqlalchemy.orm import Session

from karl.config import get_settings
from karl.models import Base


@lru_cache
def engine(url: str | None = None) -> Engine:
    return create_engine(url or get_settings().database_url, pool_pre_ping=True)


@contextmanager
def session_scope() -> Iterator[Session]:
    with Session(engine()) as s, s.begin():
        yield s


def create_schema(e: Engine) -> None:
    with e.begin() as c:
        c.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
        c.execute(text("CREATE EXTENSION IF NOT EXISTS unaccent"))
        # unaccent() is not marked immutable, but a generated column needs that
        c.execute(
            text(
                "CREATE OR REPLACE FUNCTION immutable_unaccent(t text) RETURNS text LANGUAGE sql IMMUTABLE "
                "PARALLEL SAFE STRICT AS $$ SELECT public.unaccent('public.unaccent', t) $$"
            )
        )
        Base.metadata.create_all(c)
