"""Which stored persons does a text name?"""

from __future__ import annotations

import re
from dataclasses import dataclass
from itertools import pairwise

from rapidfuzz import fuzz
from sqlalchemy import select
from sqlalchemy.orm import Session

from karl import models as m
from karl.names import normalize


@dataclass
class Link:
    athlete_id: int
    confidence: float


class AthleteMatcher:
    def __init__(self, session: Session) -> None:
        # only aliases of several words: a lone surname is too ambiguous in news text
        self.by_name: dict[str, set[int]] = {}
        for a in session.scalars(select(m.AthleteAlias)):
            if " " in a.alias:
                self.by_name.setdefault(a.alias, set()).add(a.athlete_id)
        names = sorted(self.by_name, key=len, reverse=True)
        self._rx = re.compile(r"\b(" + "|".join(map(re.escape, names)) + r")\b") if names else None
        self.by_surname: dict[str, set[int]] = {}
        for name, ids in self.by_name.items():
            self.by_surname.setdefault(name.split()[-1], set()).update(ids)

    def from_text(self, text: str) -> list[Link]:
        """Full names only. Two persons with the same name are left out instead of guessed."""
        if not self._rx or not text:
            return []
        found: dict[int, Link] = {}
        for match in self._rx.finditer(normalize(text)):
            ids = self.by_name[match.group(1)]
            if len(ids) == 1:
                aid = next(iter(ids))
                found.setdefault(aid, Link(aid, 0.95))
        return list(found.values())

    def from_question(self, text: str, min_ratio: float = 88.0) -> list[Link]:
        """Questions are typed quickly: also accept a typo in a full name, or a surname only one person has."""
        if exact := self.from_text(text):
            return exact
        words = normalize(text).split()
        found: dict[int, Link] = {}
        for first, second in pairwise(words):
            pair = f"{first} {second}"
            scored = [(fuzz.ratio(pair, n), n) for n in self.by_name if n[:1] == pair[:1]]
            top = max((s for s, _ in scored), default=0.0)
            ids = {i for s, n in scored if s == top for i in self.by_name[n]}
            if len(pair) >= 8 and top >= min_ratio and len(ids) == 1:
                found.setdefault(next(iter(ids)), Link(next(iter(ids)), 0.6))
        if not found:
            for w in words:
                ids = self.by_surname.get(w, set())
                if len(w) >= 5 and len(ids) == 1:
                    found.setdefault(next(iter(ids)), Link(next(iter(ids)), 0.6))
        return list(found.values())
