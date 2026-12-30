from datetime import UTC, datetime, timedelta

from karl import recency
from karl.embed import HashEmbedder
from karl.matcher import AthleteMatcher
from karl.models import Athlete, AthleteAlias
from karl.names import name_variants, normalize
from karl.search import fuse, search

NOW = datetime(2026, 12, 1, tzinfo=UTC)


def names(s, links):
    return {s.get(Athlete, x.athlete_id).full_name for x in links}


def test_names_in_any_spelling():
    assert normalize("Lena-Marie Lützelau") == "lena marie lutzelau"
    assert {"lena marie luetzelau", "lena lutzelau"} <= name_variants("Lena-Marie Lützelau")


def test_matcher_accepts_typos_only_in_questions(s):
    matcher = AthleteMatcher(s)
    assert names(s, matcher.from_text("LENA MARIE LUETZELAU trifft")) == {"Lena-Marie Lützelau"}
    assert matcher.from_text("Jorina Talwinkl trifft") == []
    assert names(s, matcher.from_question("Tore von Jorina Talwinkl")) == {"Jorina Talwinkel"}
    assert names(s, matcher.from_question("Und Nebelhorn?")) == {"Tabea Nebelhorn"}


def test_namesakes_are_not_guessed(s):
    s.add(Athlete(full_name="Mira Falkensteig", aliases=[AthleteAlias(alias="mira falkensteig")]))
    s.flush()
    assert AthleteMatcher(s).from_text("Mira Falkensteig trifft") == []


def test_word_parts_are_found(s):
    hits = search(s, HashEmbedder(), "Kreuzband")
    assert hits[0].item.url.endswith("/aufgebot")


def test_person_filter(s):
    keeper = s.query(Athlete).filter_by(full_name="Zoé Brühlacker").one()
    hits = search(s, HashEmbedder(), "Tore Schüsse Studium", [keeper.id])
    assert hits and all(keeper.id in {x.athlete_id for x in h.item.athletes} for h in hits)


def test_current_question_prefers_the_new_report(s):
    def order(question):
        return [h.item.url.rsplit("/", 1)[1] for h in search(s, HashEmbedder(), question)]

    now = order("Ist Lützelau verletzt?")
    assert now.index("1") < now.index("luetzelau-schulter")
    assert order("War Lützelau früher verletzt?")[0] == "luetzelau-schulter"


def test_fusion_rewards_agreement():
    scores = fuse([1, 2, 3], [2, 4])
    assert max(scores, key=scores.get) == 2


def test_recency():
    assert recency.time_sensitive("Wer ist verletzt?", NOW)
    assert not recency.time_sensitive("Wer war 2018 verletzt?", NOW)
    assert not recency.time_sensitive("Wie ist die Bilanz aktuell?", NOW)
    assert recency.factor(NOW - timedelta(days=20), NOW) == 1.0
    assert recency.factor(NOW - timedelta(days=395), NOW) == 0.5
    assert recency.factor(NOW - timedelta(days=5000), NOW) == recency.FLOOR
    assert recency.factor(None, NOW) == recency.UNDATED
