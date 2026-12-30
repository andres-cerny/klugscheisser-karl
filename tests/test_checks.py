"""The checks between the model's draft and the reader."""

import pytest

from karl.answer import Engine, quote_in
from karl.budget import BudgetExceeded
from karl.llm import Draft, DraftSentence, Evidence, Pair, WordSupport

GAME = "Wie hat Mira Falkensteig gegen Tannwil gespielt?"


class Writes:
    """A writer that returns exactly these sentences; "D1"… are found by a word in the document."""

    def __init__(self, *sentences):
        self.sentences = sentences

    def write(self, question, docs, s, budget):
        def key(word):
            return next((d.key for d in docs if word in d.text), "D99")

        return Draft(
            [DraftSentence(t, [Evidence(key(w), q, *k) for w, q, *k in ev]) for t, ev in self.sentences]
        )


class Says:
    def __init__(self, *scores):
        self.scores = list(scores)

    def score(self, pairs, s, budget):
        return self.scores


@pytest.mark.parametrize(
    ("quote", "found"),
    [
        ("erzielte zwei Tore", True),
        ("«Erzielte  zwei Tore.»", True),  # quotation marks, spacing, case and the final stop do not matter
        ("erzielte drei Tore", False),
        ("Tore", False),  # one word proves nothing
        ("zielte zwei Tore", False),  # no half words
        ("", False),
    ],
)
def test_quote_must_stand_in_the_document(quote, found):
    assert quote_in(quote, "Mira Falkensteig erzielte zwei Tore und bereitete einen Treffer vor.") is found


def test_a_shorter_number_is_not_a_quote():
    assert not quote_in("mit 3 Punkten", "Murbach ist mit 38 Punkten Erster")
    assert not quote_in("8 Punkten Erster", "Murbach ist mit 38 Punkten Erster")


def test_invented_quote_and_invented_document_are_dropped(s, settings):
    writer = Writes(
        ("Sie traf dreimal.", [("bereitete", "erzielte drei Tore")]),
        ("Sie traf zweimal.", [("steht in keinem Dokument", "erzielte zwei Tore")]),
        ("Ganz ohne Beleg.", []),
    )
    a = Engine(settings, writer, Says()).answer(s, GAME)
    assert (a.dropped, a.sentences, a.unproven, a.sources) == (3, [], [], [])


def test_true_quote_under_a_false_sentence_is_held_back(s, settings):
    writer = Writes(
        ("Sie erzielte zwei Tore.", [("bereitete", "erzielte zwei Tore")]),
        ("Sie ist die beste Spielerin der Liga.", [("bereitete", "erzielte zwei Tore")]),
    )
    a = Engine(settings, writer, Says(0.9, 0.1)).answer(s, GAME)
    assert [x.text for x in a.unproven] == ["Sie ist die beste Spielerin der Liga."]
    assert [x.text for x in a.sentences] == ["Laut Liga-Portal: Sie erzielte zwei Tore."]


def test_wording_follows_the_evidence(s, settings):
    league = ("bereitete", "Mira Falkensteig erzielte zwei Tore")
    paper = ("Schlussdrittel", "Mit zwei Toren im Schlussdrittel")
    writer = Writes(
        ("Zwei Quellen.", [league, paper]), ("Eine Quelle.", [paper]), ("Laut Verein so.", [paper])
    )
    a = Engine(settings, writer, Says(1, 1, 1)).answer(s, GAME)
    assert [(x.text, x.tone) for x in a.sentences] == [
        ("Zwei Quellen.", "sicher"),
        ("Laut Murbacher Anzeiger: Eine Quelle.", "eine_quelle"),
        ("Laut Verein so.", "eine_quelle"),
    ]


def test_tabloid_and_health_are_marked(s, engine):
    a = engine.answer(s, "Wechselt Jorina Talwinkel den Verein?")
    assert a.sentences[0].tone == "vorsicht" and a.sentences[0].text.startswith("Klatschblatt berichtet:")
    assert a.sentences[1].tone == "eine_quelle"
    league, herself = engine.answer(s, "Wer fehlt Murbach verletzt?").sentences
    assert (league.tone, herself.tone) == ("vorsicht", "eine_quelle")  # her own words need no warning


def test_document_ids_never_reach_the_reader(s, settings):
    writer = Writes(("Sie traf zweimal [D1], siehe D2.", [("bereitete", "erzielte zwei Tore")]))
    a = Engine(settings, writer, Says(1)).answer(s, GAME)
    assert a.sentences[0].text == "Laut Liga-Portal: Sie traf zweimal, siehe eine Quelle."


def test_word_support_catches_a_wrong_number():
    pair = Pair("Sie steht bei 41 Toren.", "14 Tore", "In dieser Saison 14 Tore in 15 Spielen", "Liga-Portal")
    assert WordSupport().score([pair], None, None) == [0.0]


@pytest.mark.parametrize("error", [BudgetExceeded("limit"), ConnectionError("down")])
def test_without_the_model_stored_quotes_are_shown(s, settings, error):
    class Fails:
        def write(self, *args):
            raise error

    a = Engine(settings, Fails(), Says()).answer(s, "Wie viele Tore hat Jorina Talwinkel?")
    assert a.note and "12 Tore" in a.sentences[0].text
    assert all(quote_in(q.quote, x.text) for q, x in zip(a.sources, a.sentences, strict=True))


def test_when_the_support_check_fails_sentences_are_still_checked(s, settings):
    class Fails:
        def score(self, *args):
            raise ConnectionError("down")

    writer = Writes(("Sie erzielte 5 Tore.", [("bereitete", "erzielte zwei Tore")]))
    a = Engine(settings, writer, Fails()).answer(s, GAME)
    assert a.sentences == [] and len(a.unproven) == 1


def test_nothing_stored(s, engine):
    a = engine.answer(s, "Quantenphysik Vulkanausbruch?")
    assert a.sentences == [] and a.gaps == ["Dazu ist nichts gespeichert."]
