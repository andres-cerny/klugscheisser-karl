"""Search: vectors and German full text side by side, merged by rank, then scored against the question."""

from __future__ import annotations

from dataclasses import dataclass, field

from sqlalchemy import Text, exists, func, select, text
from sqlalchemy.orm import Session

from karl import models as m
from karl import recency
from karl.embed import Embedder
from karl.names import normalize

RRF_K = 60
STOPWORDS = frozenset(
    [
        "der",
        "die",
        "das",
        "den",
        "dem",
        "des",
        "ein",
        "eine",
        "einer",
        "und",
        "oder",
        "ist",
        "sind",
        "war",
        "hat",
        "haben",
        "wie",
        "was",
        "wer",
        "wo",
        "wann",
        "warum",
        "welche",
        "welcher",
        "fuer",
        "mit",
        "von",
        "vom",
        "zum",
        "zur",
        "bei",
        "aus",
        "auf",
        "ueber",
        "im",
        "in",
        "an",
        "am",
        "es",
        "sie",
        "er",
        "the",
        "who",
        "what",
        "is",
        "are",
        "of",
        "and",
        "for",
        "with",
        "has",
    ]
)


@dataclass
class Hit:
    item: m.Item
    score: float = 0.0
    parts: dict[str, float] = field(default_factory=dict)  # how the score came about, shown by `karl search`


def terms(question: str) -> list[str]:
    return [t for t in normalize(question).split() if len(t) > 2 and t not in STOPWORDS]


def _allowed(athlete_ids: list[int] | None):
    q = select(m.Item.id)
    if athlete_ids:
        q = q.where(
            exists().where(m.ItemAthlete.item_id == m.Item.id, m.ItemAthlete.athlete_id.in_(athlete_ids))
        )
    return q


def vector_rows(
    s: Session, embedder: Embedder, question: str, athlete_ids: list[int] | None, k: int
) -> list[int]:
    # the index returns its nearest rows BEFORE the person filter; iterative scan goes on until k rows are left
    s.execute(text("SET LOCAL hnsw.iterative_scan = strict_order"))
    distance = m.Embedding.vector.cosine_distance(embedder.embed(question))
    return list(
        s.scalars(
            select(m.Embedding.item_id)
            .where(m.Embedding.model == embedder.model, m.Embedding.item_id.in_(_allowed(athlete_ids)))
            .order_by(distance)
            .limit(k)
        )
    )


def fulltext_rows(s: Session, question: str, athlete_ids: list[int] | None, k: int) -> list[int]:
    def any_word(config: str):
        """ "a & b" -> "a | b" (one matching word is enough), and long words also match as word starts, so
        "kreuzband" finds "Kreuzbandriss"."""
        q = func.cast(func.websearch_to_tsquery(config, func.immutable_unaccent(question)), Text())
        q = func.replace(q, "&", "|")
        return func.to_tsquery(config, func.regexp_replace(q, "'([^' ]{5,})'", "'\\1':*", "g"))

    query = any_word("german").op("||")(any_word("simple"))
    return list(
        s.scalars(
            select(m.Item.id)
            .where(m.Item.id.in_(_allowed(athlete_ids)), m.Item.search_tsv.op("@@")(query))
            .order_by(func.ts_rank_cd(m.Item.search_tsv, query, 1).desc())  # 1: long texts do not win by size
            .limit(k)
        )
    )


def fuse(*rankings: list[int]) -> dict[int, float]:
    """Reciprocal rank fusion: a document high up in both lists beats one that leads only one of them."""
    out: dict[int, float] = {}
    for ranking in rankings:
        for i, item_id in enumerate(ranking):
            out[item_id] = out.get(item_id, 0.0) + 1 / (RRF_K + i + 1)
    return out


def word_overlap(question: str, document: str) -> float:
    """Share of the question's words found in the document (same word start counts)."""
    wanted = terms(question)
    if not wanted:
        return 0.5
    words = set(normalize(document).split())
    return sum(1 for t in wanted if any(w.startswith(t[:5]) for w in words)) / len(wanted)


def search(
    s: Session,
    embedder: Embedder,
    question: str,
    athlete_ids: list[int] | None = None,
    limit: int = 8,
    min_score: float = 0.15,
) -> list[Hit]:
    fused = fuse(
        vector_rows(s, embedder, question, athlete_ids, 40), fulltext_rows(s, question, athlete_ids, 40)
    )
    fresh_matters = recency.time_sensitive(question)
    hits = []
    for item in s.scalars(select(m.Item).where(m.Item.id.in_(fused))):
        overlap = word_overlap(question, f"{item.title or ''} {item.text}")
        fresh = recency.factor(item.published_at) if fresh_matters else 1.0
        hit = Hit(item, overlap * fresh + fused[item.id])
        hit.parts = {"words": round(overlap, 3), "fresh": round(fresh, 3), "rank": round(fused[item.id], 4)}
        if overlap >= min_score:
            hits.append(hit)
    return sorted(hits, key=lambda h: h.score, reverse=True)[:limit]
