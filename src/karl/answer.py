"""The answer engine: find documents, let the model write, and show only what survives the checks.

A model that is told to cite will still sometimes invent a quote, or put a true quote under a false sentence. So the
model's draft is treated as a claim, not as an answer. For every sentence:

1. every cited document must be one that was handed to the model,
2. every quote must stand in that document word for word (apart from quotation marks and spacing),
3. a second check asks whether the quote really carries the sentence.

If 1 or 2 fails the sentence is dropped. If 3 fails it is shown apart, as "not proven". What is left is worded by how
well it is backed: two sources are stated plainly, one source is named, a tabloid is marked."""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from datetime import datetime

from sqlalchemy.orm import Session

from karl import budget as budgets
from karl import models as m
from karl.config import Settings
from karl.embed import Embedder, HashEmbedder
from karl.llm import Claude, Doc, Draft, Pair, ScriptedWriter, Support, WordSupport, Writer
from karl.matcher import AthleteMatcher
from karl.names import normalize
from karl.search import Hit, search, terms, word_overlap

log = logging.getLogger(__name__)

SENSITIVE = {"beziehung", "gesundheit"}

_DOC_BRACKETS = re.compile(r"\s*[\[(]\s*D\d+(?:\s*[,;/]\s*D\d+)*\s*[\])]")
_DOC_REF = re.compile(r"\bD\d+\b")
_QUOTES = re.compile(r"[\"'«»„“”‚‘’`´]")
_SPACE = re.compile(r"\s+")
# the sentence already says where it comes from ("Laut …", "… berichtet", "sagt sie")
_ATTRIBUTED = re.compile(
    r"\b(laut|gemäss|gemäß|zufolge|berichtet\w*|schreibt\w*|schrieb\w*|sagt\w*|erzählt\w*|meldet\w*)\b", re.I
)


@dataclass
class Source:
    nr: int
    name: str
    date: str
    url: str
    quote: str
    caution: bool = False


@dataclass
class Sentence:
    text: str
    sources: list[int]
    tone: str = "sicher"  # sicher | eine_quelle | vorsicht | nicht_belegt


@dataclass
class Answer:
    question: str
    data_as_of: str  # date of the newest document in the database
    persons: list[str] = field(default_factory=list)
    sentences: list[Sentence] = field(default_factory=list)
    unproven: list[Sentence] = field(default_factory=list)
    sources: list[Source] = field(default_factory=list)
    gaps: list[str] = field(default_factory=list)
    dropped: int = 0  # sentences with an invented quote or document
    read: list[str] = field(default_factory=list)  # addresses of the documents the model was given
    cost_usd: float = 0.0
    note: str | None = None


def norm_quote(text: str) -> str:
    t = _QUOTES.sub("", text).replace("…", "...").replace("[...]", "...")
    return _SPACE.sub(" ", t).strip(" .,;:!?-–—").casefold()


def quote_in(quote: str, document: str) -> bool:
    """Word for word, at least two words, and only whole words at both ends."""
    q = norm_quote(quote)
    return (
        len(q.split()) >= 2 and re.search(rf"(?<!\w){re.escape(q)}(?!\w)", norm_quote(document)) is not None
    )


def quote_context(quote: str, text: str, width: int = 350) -> str:
    """The text around the quote."""
    low, words = text.casefold(), norm_quote(quote).split()
    for n in (6, 4, 2):
        if (pos := low.find(" ".join(words[:n]))) >= 0:
            return text[max(0, pos - width) : pos + len(quote) + width]
    return text[: 2 * width]


def _date(d: datetime | None) -> str:
    return d.strftime("%d.%m.%Y") if d else "ohne Datum"


def to_doc(key: str, item: m.Item) -> Doc:
    return Doc(
        key=key,
        text=f"{item.title}. {item.text}" if item.title else item.text,
        source=item.source_name,
        url=item.url,
        date=_date(item.published_at),
        persons=sorted(ia.athlete.full_name for ia in item.athletes),
        caution=item.caution,
        own_words=item.source_kind == "self",
    )


def _tone(docs: list[Doc], kinds: set[str]) -> str:
    if any(d.caution for d in docs):
        return "vorsicht"
    if kinds & SENSITIVE and not any(d.own_words for d in docs):
        return "vorsicht"
    return "sicher" if len({d.source for d in docs}) >= 2 else "eine_quelle"


def _worded(text: str, tone: str, d: Doc) -> str:
    """A sentence with one source must not sound like common knowledge."""
    if tone == "sicher" or _ATTRIBUTED.search(text) or d.source.casefold() in text.casefold():
        return text
    return f"{d.source} berichtet: {text}" if d.caution else f"Laut {d.source}: {text}"


class Engine:
    def __init__(
        self,
        settings: Settings,
        writer: Writer | None = None,
        support: Support | None = None,
        embedder: Embedder | None = None,
    ) -> None:
        self.settings = settings
        self.embedder = embedder or HashEmbedder()
        if writer is None or support is None:
            claude = None if settings.demo_mode else Claude(settings)
            writer = writer or claude or ScriptedWriter(settings.demo_dir / "answers.yaml")
            support = support or claude or WordSupport()
        self.writer, self.support = writer, support

    def find(self, s: Session, question: str) -> tuple[list[m.Athlete], list[Hit]]:
        links = AthleteMatcher(s).from_question(question)
        persons = [s.get(m.Athlete, ln.athlete_id) for ln in links]
        limit = self.settings.documents_per_answer
        return persons, search(s, self.embedder, question, [p.id for p in persons] or None, limit)

    def answer(self, s: Session, question: str) -> Answer:
        question = " ".join(question.split())[:500]
        newest = (
            s.query(m.Item.published_at).order_by(m.Item.published_at.desc().nulls_last()).limit(1).scalar()
        )
        result = Answer(question, _date(newest))
        budget = budgets.for_answer(s, self.settings)
        persons, hits = self.find(s, question)
        result.persons = [p.full_name for p in persons]
        docs = [to_doc(f"D{i}", h.item) for i, h in enumerate(hits, 1)]
        result.read = [d.url for d in docs]
        if not docs:
            result.gaps = ["Dazu ist nichts gespeichert."]
            return result
        try:
            draft = self.writer.write(question, docs, s, budget)
        except budgets.BudgetExceeded:
            draft, result.note = Draft(), "Kostenlimit erreicht: nur gespeicherte Dokumente, kein KI-Text."
        except Exception as exc:  # a model that is down must not take the stored documents down with it
            log.warning("the writer failed: %s", exc)
            draft, result.note = Draft(), "Der KI-Dienst antwortet nicht: nur gespeicherte Dokumente."
        self._check(draft, docs, result, s, budget)
        if not result.sentences and not result.unproven and not result.dropped:
            self._closest(question, docs, result)
        result.gaps += [_DOC_REF.sub("eine Quelle", _DOC_BRACKETS.sub("", g)) for g in draft.gaps]
        result.cost_usd = round(budget.spent, 5)
        return result

    def _check(
        self, draft: Draft, docs: list[Doc], result: Answer, s: Session, budget: budgets.Budget
    ) -> None:
        by_key = {d.key: d for d in docs}
        kept: list[tuple[str, list[tuple[Doc, str]], set[str]]] = []
        for x in draft.sentences:
            cited = [(by_key.get(e.doc), e.quote) for e in x.evidence]
            if not cited or any(d is None or not quote_in(q, d.text) for d, q in cited):
                result.dropped += 1
                continue
            text = _DOC_REF.sub("eine Quelle", _DOC_BRACKETS.sub("", x.text)).strip()
            kept.append((text, cited, {e.kind for e in x.evidence}))

        numbers: dict[tuple[str, str], int] = {}

        def number(d: Doc, quote: str) -> int:
            key = (d.key, norm_quote(quote))
            if key not in numbers:
                numbers[key] = len(result.sources) + 1
                result.sources.append(Source(numbers[key], d.source, d.date, d.url, quote, d.caution))
            return numbers[key]

        for (text, cited, kinds), score in zip(kept, self._scores(kept, s, budget), strict=True):
            sources = [number(d, q) for d, q in cited]
            if score < self.settings.support_threshold:
                result.unproven.append(Sentence(text, sources, "nicht_belegt"))
                continue
            tone = _tone([d for d, _ in cited], kinds)
            result.sentences.append(Sentence(_worded(text, tone, cited[0][0]), sources, tone))

    def _scores(self, kept: list, s: Session, budget: budgets.Budget) -> list[float]:
        pairs = [
            Pair(
                text,
                " / ".join(q for _, q in cited),
                "\n…\n".join(quote_context(q, d.text) for d, q in cited),
                " + ".join(d.header for d, _ in cited),
            )
            for text, cited, _ in kept
        ]
        if not pairs:
            return []
        try:
            return self.support.score(pairs, s, budget)
        except Exception as exc:  # never show a sentence unchecked: the simple check takes over
            log.warning("the support check failed, using the word check: %s", exc)
            return WordSupport().score(pairs, s, budget)

    @staticmethod
    def _closest(question: str, docs: list[Doc], result: Answer) -> None:
        """No text from a model: the best sentences of the closest documents, as quotes."""
        candidates = []
        for rank, d in enumerate(docs[:3]):
            names = {w[:5] for w in normalize(" ".join(d.persons)).split()}
            asked = " ".join(
                t for t in terms(question) if t[:5] not in names
            )  # her name is everywhere anyway
            for x in re.split(r"(?<=[.!?])\s+", d.text):
                named = [p for p in d.persons if normalize(p) in normalize(x)]
                about_others = result.persons and named and not set(named) & set(result.persons)
                if len(x.split()) >= 3 and not about_others:
                    candidates.append((word_overlap(asked, x), -rank, d, x))
        best = max((c[0] for c in candidates), default=0.0)
        shown: set[str] = set()
        for score, _, d, x in sorted(candidates, key=lambda c: c[:2], reverse=True):
            if score < best or d.key in shown:
                continue
            shown.add(d.key)
            nr = len(result.sources) + 1
            result.sources.append(Source(nr, d.source, d.date, d.url, x, d.caution))
            tone = "vorsicht" if d.caution else "eine_quelle"
            result.sentences.append(Sentence(f"Laut {d.source}: «{x}»", [nr], tone))
