# Klugscheisser Karl

Karl is a research assistant that only says what it can prove. I built it for a sports journalist who prepares
broadcasts and interviews, where a wrong number said on air cannot be taken back. Every sentence comes with a verbatim
quote, a source and a date, and a sentence that cannot be backed is not shown as a fact.

This repository is a showcase: the core of the project, condensed to what can be read in half an hour. The full
application is private and in daily use since October 2026. All teams, players and reports in here are made up.

![An answer with numbered sources, and a box with two sentences that were held back](docs/pictures/answer.png)

The picture is from the demo, where a prepared draft of four sentences stands in for the model, two of them wrong on
purpose. One quotes something nobody said, so it was dropped. One puts a true quote under a wrong number (41 goals
instead of 14), so it is shown apart as not proven. The other two are left.

## The idea

A language model that is told to cite its sources still invents a quote now and then, or puts a true quote under a false
sentence. So Karl treats what the model writes as a claim, and checks it with code before anybody reads it.

```mermaid
flowchart LR
  q[Question] --> n[Who is it about?] --> s[Search: vectors + German full text]
  s --> w[Model writes sentences with quotes]
  w --> c1{Quote in the document,<br>word for word?}
  c1 -- no --> x[Dropped]
  c1 -- yes --> c2{Does it carry<br>the sentence?}
  c2 -- no --> u[Shown as not proven]
  c2 -- yes --> t[Worded by how well it is backed] --> a[Answer]
```

Two sources: stated plainly. One source: "Laut Liga-Portal: …". A tabloid, or somebody's health: marked with a warning.

## Where to look

| File | What it shows |
|---|---|
| [`answer.py`](src/karl/answer.py) | The engine and its checks. Start here. |
| [`search.py`](src/karl/search.py), [`recency.py`](src/karl/recency.py) | Two searches merged by rank. A question about today prefers today's reports. |
| [`matcher.py`](src/karl/matcher.py) | Finds persons despite typos and umlauts, and never guesses between two with the same name. |
| [`budget.py`](src/karl/budget.py) | A spending limit per answer, per day and per user. At the limit Karl shows stored quotes instead of failing. |
| [`mcp_server.py`](src/karl/mcp_server.py), [`access.py`](src/karl/access.py) | Other assistants such as Perplexity or Claude can ask Karl over MCP, each user with a personal key. |
| [`evaluation.py`](src/karl/evaluation.py) | Fixed questions with known facts. For a missing fact it says where it was lost: not stored, not found or not used. |
| [`tests/`](tests) | The checks, with invented quotes, wrong numbers and a model that is down. |

## Try it

You need [uv](https://docs.astral.sh/uv/) and Docker. No API key is needed.

```bash
docker compose up -d --wait   # Postgres with pgvector
uv run karl setup             # tables and the made-up league
uv run karl web               # http://127.0.0.1:8000
uv run karl check             # the fixed questions
uv run pytest
```

Without a key, a few answers written by hand, some of them wrong on purpose, take the place of the model and go through
the same checks. A simple word comparison takes the place of the second check. With `KARL_ANTHROPIC_API_KEY` in a `.env`
file, Claude does both. The interface is German, because its user is.

## What the full application adds

It is not part of this repository: collecting and updating the data every night, season statistics, pages for games and
tournaments, a chat with follow-up questions, a second attempt when the first answer is not enough, several sports side by
side, and deployment with backups.

Built with Python, PostgreSQL (pgvector), SQLAlchemy, Starlette, the MCP Python SDK and the Anthropic API.
