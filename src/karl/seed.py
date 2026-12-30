"""Fill the database with the made-up demo league."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import yaml
from sqlalchemy.orm import Session

from karl import models as m
from karl.embed import Embedder, HashEmbedder
from karl.matcher import AthleteMatcher
from karl.names import name_variants


def add_item(s: Session, matcher: AthleteMatcher, embedder: Embedder, **fields) -> m.Item:
    """Store one document: find the persons it names, and embed it."""
    item = m.Item(**fields)
    s.add(item)
    s.flush()
    words = f"{item.title or ''} {item.text}"
    for link in matcher.from_text(words):
        item.athletes.append(m.ItemAthlete(athlete_id=link.athlete_id, confidence=link.confidence))
    s.add(m.Embedding(item_id=item.id, model=embedder.model, vector=embedder.embed(words)))
    return item


def seed(s: Session, path: Path, embedder: Embedder | None = None, now: datetime | None = None) -> int:
    data = yaml.safe_load(path.read_text())
    now, embedder = now or datetime.now(UTC), embedder or HashEmbedder()
    for t in data["teams"]:
        team = m.Team(name=t["name"])
        for p in t["players"]:
            a = m.Athlete(full_name=p["name"], position=p["position"], number=p["number"])
            a.aliases = [m.AthleteAlias(alias=v) for v in sorted(name_variants(p["name"]))]
            team.athletes.append(a)
        s.add(team)
    s.flush()
    matcher = AthleteMatcher(s)
    for i in data["items"]:
        add_item(
            s,
            matcher,
            embedder,
            url=i["url"],
            source_name=i["source"],
            source_kind=i["kind"],
            title=i["title"],
            text=i["text"].strip(),
            published_at=now - timedelta(days=i["days_ago"]),
        )
    return len(data["items"])
