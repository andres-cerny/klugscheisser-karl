"""Date-aware ranking for questions about the current state.

"Who is injured?" must not be answered with a report from three years ago, however well its words match. For such
questions a document's score falls with its age. Old documents are never dropped, and questions about the past are
left alone."""

from __future__ import annotations

import re
from datetime import UTC, datetime

CURRENT_Q = re.compile(
    r"\baktuell|\bderzeit|\bmomentan|\bzurzeit|\bgerade\b|\bneueste|\bnews\b|\bheute\b|verletz|\bausfall|\bfehlt\b|"
    r"\bfehlen\b|\babsage|\bform\b|\bfit\b|\blatest\b|\bcurrent(ly)?\b|\binjur|\bnow\b",
    re.I,
)
HISTORY_Q = re.compile(
    r"\bdamals\b|\bfrüher\b|\bgeschichte\b|\bhistor|\bbilanz\b|\bkarriere\b|\bwerdegang\b|\bhistory\b|\bever\b",
    re.I,
)
_YEAR = re.compile(r"\b(19[5-9]\d|20\d\d)\b")

GRACE_DAYS = 30  # up to this age no penalty
YEAR_DAYS = 365  # one year older: half the score
FLOOR = 0.4  # the oldest documents keep at least this share
UNDATED = 0.7


def time_sensitive(question: str, now: datetime | None = None) -> bool:
    """Does the question ask how things stand now? A past year in it ("WM 2018") makes it a history question."""
    if not CURRENT_Q.search(question) or HISTORY_Q.search(question):
        return False
    year = (now or datetime.now(UTC)).year
    return not any(int(y) < year for y in _YEAR.findall(question))


def factor(published: datetime | None, now: datetime | None = None) -> float:
    if published is None:
        return UNDATED
    days = ((now or datetime.now(UTC)) - published).days - GRACE_DAYS
    return 1.0 if days <= 0 else max(FLOOR, 1.0 / (1.0 + days / YEAR_DAYS))
