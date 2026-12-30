"""Spending limits for one answer: per question, per day, and per colleague.

Every paid call asks `before_call()` first and books its cost afterwards. When a limit is reached the call is
refused, and the answer falls back to the best stored documents without a model. It never fails and never overspends
by more than the one call that was already running."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from karl import access
from karl import models as m
from karl.config import Settings


class BudgetExceeded(Exception):
    """A paid call was refused."""


@dataclass
class Budget:
    max_usd: float
    daily_cap_usd: float
    spent_today: float = 0.0
    key_cap_usd: float | None = None
    key_spent_today: float = 0.0
    spent: float = 0.0
    calls: int = 0

    def left(self) -> float:
        limits = [self.max_usd, self.daily_cap_usd - self.spent_today]
        if self.key_cap_usd is not None:
            limits.append(self.key_cap_usd - self.key_spent_today)
        return max(0.0, min(limits) - self.spent)

    def before_call(self) -> None:
        if self.left() <= 1e-9:
            raise BudgetExceeded("the spending limit for this answer, this day or this key is reached")

    def charge(self, s: Session, purpose: str, usd: float) -> None:
        self.spent += usd
        self.calls += 1
        actor = access.current()
        s.add(m.CostLedger(purpose=purpose, usd=usd, access_key_id=actor.key_id if actor else None))


def _spent(s: Session, key_id: int | None = None) -> float:
    q = select(func.coalesce(func.sum(m.CostLedger.usd), 0.0)).where(
        m.CostLedger.at >= datetime.now(UTC) - timedelta(hours=24)
    )
    if key_id is not None:
        q = q.where(m.CostLedger.access_key_id == key_id)
    return float(s.scalar(q))


def for_answer(s: Session, settings: Settings) -> Budget:
    b = Budget(settings.answer_max_usd, settings.daily_cap_usd, spent_today=_spent(s))
    if actor := access.current():
        b.key_cap_usd = settings.key_daily_cap_usd if actor.daily_cap_usd is None else actor.daily_cap_usd
        b.key_spent_today = _spent(s, actor.key_id)
    return b
