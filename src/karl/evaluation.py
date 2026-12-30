"""Fixed questions with known facts: is the answer right, and if not, where did the fact get lost?

"The answer is wrong" does not say what to fix. So every expected fact is followed along its way: is it stored at
all, was its document handed to the model, did the answer use it? The first station that lost it is the one to fix."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import yaml
from sqlalchemy import select
from sqlalchemy.orm import Session

from karl import models as m
from karl.answer import Engine

OK = "ok"
NOT_STORED = "nicht gespeichert"  # fix the data
NOT_DELIVERED = "nicht geliefert"  # fix the search
NOT_USED = "nicht genutzt"  # fix the prompt or the checks


@dataclass
class Result:
    question: str
    facts: dict[str, str] = field(default_factory=dict)  # expected words -> station
    forbidden: list[str] = field(default_factory=list)  # words the answer stated although it must not
    dropped: int = 0
    unproven: int = 0

    @property
    def right(self) -> bool:
        return not self.forbidden and all(v == OK for v in self.facts.values())


def evaluate(s: Session, engine: Engine, path: Path) -> list[Result]:
    out = []
    for q in yaml.safe_load(path.read_text()):
        a = engine.answer(s, q["frage"])
        shown = " ".join(x.text for x in a.sentences).casefold()
        r = Result(q["frage"], dropped=a.dropped, unproven=len(a.unproven))
        for f in q.get("fakten", []):
            if f["muster"].casefold() in shown:
                station = OK
            elif s.scalar(select(m.Item.id).where(m.Item.url == f["quelle"])) is None:
                station = NOT_STORED
            else:
                station = NOT_USED if f["quelle"] in a.read else NOT_DELIVERED
            r.facts[f["muster"]] = station
        r.forbidden = [w for w in q.get("nie", []) if w.casefold() in shown]
        out.append(r)
    return out
