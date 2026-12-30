"""Personal access keys for colleagues.

Only the SHA-256 of a key is stored, plus a short visible prefix to recognise it in a list. The key is shown once.
Who is calling is a context variable, so the cost of an answer is booked on the right person without passing a user
object through every function."""

from __future__ import annotations

import contextvars
import hashlib
import secrets
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from karl import models as m

KEY_PREFIX = "karl_"
VISIBLE_CHARS = 8


@dataclass(frozen=True)
class Actor:
    key_id: int
    name: str
    daily_cap_usd: float | None = None


_current: contextvars.ContextVar[Actor | None] = contextvars.ContextVar("access_actor", default=None)


def current() -> Actor | None:
    """The colleague whose key was used; None = the owner."""
    return _current.get()


@contextmanager
def acting(actor: Actor | None) -> Iterator[None]:
    token = _current.set(actor)
    try:
        yield
    finally:
        _current.reset(token)


def hash_key(raw: str) -> str:
    return hashlib.sha256(raw.strip().encode()).hexdigest()


def create(s: Session, name: str, daily_cap_usd: float | None = None) -> tuple[m.AccessKey, str]:
    """Returns (row, key). The full key exists only in this return value."""
    clean = " ".join(name.split())
    if not clean:
        raise ValueError("a key needs a name")
    if daily_cap_usd is not None and daily_cap_usd < 0:
        raise ValueError("the daily cap cannot be negative")
    raw = KEY_PREFIX + secrets.token_urlsafe(32)
    row = m.AccessKey(
        name=clean[:120],
        prefix=raw[: len(KEY_PREFIX) + VISIBLE_CHARS],
        key_hash=hash_key(raw),
        daily_cap_usd=daily_cap_usd,
    )
    s.add(row)
    s.flush()
    return row, raw


def verify(s: Session, raw: str) -> Actor | None:
    if not raw.startswith(KEY_PREFIX):
        return None
    row = s.scalar(
        select(m.AccessKey).where(m.AccessKey.key_hash == hash_key(raw), m.AccessKey.revoked.is_(False))
    )
    return Actor(row.id, row.name, row.daily_cap_usd) if row else None
