"""Command line: karl setup | ask | search | check | key | web | mcp"""

from __future__ import annotations

import typer
import uvicorn

from karl import access
from karl.answer import Engine
from karl.config import get_settings
from karl.db import create_schema, engine, session_scope
from karl.models import Base

app = typer.Typer(no_args_is_help=True, add_completion=False)


@app.command()
def setup() -> None:
    """Create the tables and load the made-up demo league. Deletes what was in Karl's tables before."""
    from karl.seed import seed

    Base.metadata.drop_all(engine())
    create_schema(engine())
    with session_scope() as s:
        n = seed(s, get_settings().demo_dir / "data.yaml")
    typer.echo(f"{n} documents stored")


@app.command()
def ask(question: str) -> None:
    """Answer one question."""
    from karl.mcp_server import as_markdown

    with session_scope() as s:
        a = Engine(get_settings()).answer(s, question)
    typer.echo(as_markdown(a))
    typer.echo(f"\n{len(a.read)} documents read, {a.dropped} sentences dropped, ${a.cost_usd:.4f}")


@app.command()
def search(query: str) -> None:
    """Search without a model, with the parts of each score."""
    from karl.search import search as run

    with session_scope() as s:
        for h in run(s, Engine(get_settings()).embedder, query):
            typer.echo(f"{h.score:.3f} {h.parts} {h.item.source_name}: {h.item.title or h.item.text[:60]}")


@app.command()
def check() -> None:
    """Ask the fixed questions and show where a fact got lost. Exit code 1 when an answer is wrong."""
    from karl.evaluation import evaluate

    with session_scope() as s:
        results = evaluate(s, Engine(get_settings()), get_settings().demo_dir / "gold.yaml")
    for r in results:
        typer.echo(f"{'✓' if r.right else '✗'} {r.question}  (dropped {r.dropped}, not proven {r.unproven})")
        for fact, station in r.facts.items():
            typer.echo(f"    {fact}: {station}")
        for word in r.forbidden:
            typer.echo(f"    must not be there: {word}")
    right = sum(r.right for r in results)
    typer.echo(f"{right} of {len(results)} right")
    raise typer.Exit(0 if right == len(results) else 1)


@app.command()
def key(name: str, daily_cap_usd: float | None = None) -> None:
    """Make a personal key for a colleague. It is shown once."""
    with session_scope() as s:
        _, raw = access.create(s, name, daily_cap_usd)
    typer.echo(raw)


@app.command()
def web(port: int = 8000) -> None:
    """The web app, on this computer only: it has no login."""
    from karl.web import create_app

    uvicorn.run(create_app(Engine(get_settings())), host="127.0.0.1", port=port)


@app.command()
def mcp(port: int = 8001) -> None:
    """The MCP server at /mcp. Needs KARL_OWNER_TOKEN."""
    from karl.mcp_server import protected_app

    settings = get_settings()
    uvicorn.run(protected_app(Engine(settings), settings), host="127.0.0.1", port=port)
