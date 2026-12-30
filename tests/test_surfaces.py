"""The web app, the MCP server, the command line and the evaluation, from the outside."""

import html

import pytest
from sqlalchemy.orm import Session
from starlette.testclient import TestClient
from typer.testing import CliRunner

from karl import access, cli, evaluation
from karl.config import Settings
from karl.mcp_server import protected_app
from karl.models import AccessKey
from karl.web import EXAMPLES, create_app

OWNER = "owner-token-for-the-tests"


def test_every_demo_question_is_answered_right(s, engine):
    results = evaluation.evaluate(s, engine, Settings().demo_dir / "gold.yaml")
    assert len(results) == 5 and all(r.right for r in results), results


def test_the_evaluation_says_where_a_fact_was_lost(s, engine, tmp_path):
    gold = tmp_path / "gold.yaml"
    gold.write_text(
        "- frage: Wer fehlt Murbach verletzt?\n"
        "  fakten:\n"
        "    - {muster: a1, quelle: 'https://nowhere.example'}\n"
        "    - {muster: b2, quelle: 'https://klatsch.example/talwinkel-wechsel'}\n"
        "    - {muster: c3, quelle: 'https://liga.example/teams/murbach/aufgebot'}\n"
        "  nie: [Kreuzbandriss]\n"
    )
    (r,) = evaluation.evaluate(s, engine, gold)
    assert list(r.facts.values()) == [evaluation.NOT_STORED, evaluation.NOT_DELIVERED, evaluation.NOT_USED]
    assert r.forbidden == ["Kreuzbandriss"] and not r.right


def test_web_pages(engine):
    web = TestClient(create_app(engine))
    assert "EHC Murbach" in web.get("/").text
    page = web.get("/", params={"frage": EXAMPLES[0]}).text
    assert "1 Satz verworfen" in page and "<s>Sie steht in dieser Saison bei 41 Toren.</s>" in page
    assert "beste Spiel ihrer Karriere" not in page
    person = next(x for x in web.get("/").text.split('"') if x.startswith("/person/"))
    assert web.get(person).status_code == 200 and web.get("/person/99999").status_code == 404


def test_questions_are_escaped(engine):
    page = TestClient(create_app(engine)).get("/", params={"frage": "<script>alert(1)</script>"}).text
    assert "<script>" not in page and html.escape("<script>") in page


def call(client, key, tool, **arguments):
    return client.post(
        "/mcp",
        headers={"Authorization": f"Bearer {key}", "Accept": "application/json, text/event-stream"},
        json={
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": tool, "arguments": arguments},
        },
    )


@pytest.fixture
def mcp(engine, settings):
    with TestClient(protected_app(engine, settings), base_url="http://127.0.0.1:8001") as client:
        yield client


def test_mcp_tools(mcp):
    assert "Kreuzbandriss" in call(mcp, OWNER, "frage", question="Wer fehlt Murbach verletzt?").text
    assert "liga.example" in call(mcp, OWNER, "suche", query="Kreuzbandriss").text
    assert "Jorina Talwinkel" in call(mcp, OWNER, "aufgebot", team="tannwil").text
    assert "nicht gespeichert" in call(mcp, OWNER, "aufgebot", team="%").text


@pytest.mark.parametrize("path", ["/mcp", "/mcp%0A", "/mcp/", "//mcp"])
def test_no_way_in_without_a_key(mcp, path):
    for key in ("", "wrong", "karl_wrong"):
        for method in ("GET", "POST", "DELETE"):
            r = mcp.request(method, path, headers={"Authorization": f"Bearer {key}"}, follow_redirects=False)
            assert r.status_code in (401, 404, 307), (method, path, r.status_code)


def test_a_colleagues_key_opens_the_door_until_it_is_revoked(mcp, database):
    with Session(database) as s, s.begin():
        row, raw = access.create(s, "Anna")
        key_id = row.id
    assert call(mcp, raw, "suche", query="Kreuzbandriss").status_code == 200
    with Session(database) as s, s.begin():
        s.get(AccessKey, key_id).revoked = True
    assert call(mcp, raw, "suche", query="Kreuzbandriss").status_code == 401


def test_the_mcp_server_does_not_start_without_a_key(engine):
    with pytest.raises(SystemExit):
        protected_app(engine, Settings(_env_file=None, owner_token=None))


def test_command_line(engine, database, monkeypatch):
    monkeypatch.setattr(cli, "engine", lambda: database)
    run = CliRunner().invoke
    assert "12 documents" in run(cli.app, ["setup"]).output
    assert "1 sentences dropped" in run(cli.app, ["ask", EXAMPLES[0]]).output
    assert "Liga-Portal" in run(cli.app, ["search", "Kreuzbandriss"]).output
    assert run(cli.app, ["check"]).exit_code == 0
