import json
from types import SimpleNamespace as N

import pytest

from karl import access, budget
from karl.answer import Engine
from karl.config import Settings
from karl.llm import Claude
from karl.models import AccessKey, CostLedger


class FakeApi:
    """Answers like the Anthropic client and counts the calls."""

    def __init__(self, *answers, tokens=(1000, 100)):
        self.answers, self.tokens, self.asked = list(answers), tokens, []
        self.messages = N(create=self.create)

    def create(self, **kwargs):
        self.asked.append(kwargs)
        usage = N(input_tokens=self.tokens[0], output_tokens=self.tokens[1])
        return N(content=[N(type="text", text=json.dumps(self.answers.pop(0)))], usage=usage)


WRITTEN = {
    "saetze": [
        {
            "satz": "Jorina Talwinkel hat 12 Tore erzielt.",
            "belege": [{"dok": "D1", "zitat": "In dieser Saison 12 Tore", "art": "anderes"}],
        }
    ],
    "luecken": [],
}
QUESTION = "Wie viele Tore hat Jorina Talwinkel in dieser Saison?"


def claude_engine(api, **kwargs):
    settings = Settings(_env_file=None, anthropic_api_key="not-a-real-key", **kwargs)
    model = Claude(settings, api)
    return Engine(settings, model, model)


def test_both_calls_are_booked(s):
    api = FakeApi(WRITTEN, {"werte": [95]})
    a = claude_engine(api).answer(s, QUESTION)
    s.flush()
    assert [x.text for x in a.sentences] == ["Laut Liga-Portal: Jorina Talwinkel hat 12 Tore erzielt."]
    assert [x.purpose for x in s.query(CostLedger).order_by(CostLedger.id)] == ["answer", "support"]
    assert a.cost_usd == pytest.approx(2 * (1000 * 2 + 100 * 10) / 1e6)
    assert "12 Tore" in api.asked[0]["messages"][0]["content"]


def test_answer_limit_stops_the_second_call(s):
    api = FakeApi(WRITTEN, {"werte": [95]})
    a = claude_engine(api, answer_max_usd=0.001).answer(s, QUESTION)
    assert len(api.asked) == 1 and a.sentences  # the word check took over


def test_daily_limit_stops_every_call(s):
    s.add(CostLedger(purpose="answer", usd=2.0))
    s.flush()
    api = FakeApi()
    a = claude_engine(api).answer(s, QUESTION)
    assert api.asked == [] and a.note.startswith("Kostenlimit") and a.sentences


def test_a_colleague_has_an_own_limit(s, settings):
    row, raw = access.create(s, "Anna  Muster", daily_cap_usd=0.1)
    actor = access.verify(s, raw)
    assert (actor.name, actor.key_id) == ("Anna Muster", row.id)
    with access.acting(actor):
        budget.for_answer(s, settings).charge(s, "answer", 0.1)
        s.flush()
        with pytest.raises(budget.BudgetExceeded):
            budget.for_answer(s, settings).before_call()
    budget.for_answer(s, settings).before_call()  # the owner goes on


def test_a_limit_of_zero_means_nothing(s, settings):
    _, raw = access.create(s, "Gast", daily_cap_usd=0)
    with access.acting(access.verify(s, raw)), pytest.raises(budget.BudgetExceeded):
        budget.for_answer(s, settings).before_call()


def test_only_the_hash_is_stored_and_a_revoked_key_is_dead(s):
    row, raw = access.create(s, "Anna")
    stored = s.get(AccessKey, row.id)
    assert raw not in vars(stored).values() and stored.key_hash == access.hash_key(raw)
    assert access.verify(s, raw + "x") is None and access.verify(s, "") is None
    stored.revoked = True
    s.flush()
    assert access.verify(s, raw) is None


@pytest.mark.parametrize(("name", "cap"), [("  ", None), ("Anna", -1)])
def test_bad_keys_are_refused(s, name, cap):
    with pytest.raises(ValueError):
        access.create(s, name, cap)
