"""The MCP server: other assistants (Perplexity, Claude) ask Karl through three read-only tools.

The key check wraps the MCP routes themselves and never looks at the path. A check that compares paths can be walked
around with an oddly written address; a check on the route cannot."""

from __future__ import annotations

import hmac

from mcp.server.mcpserver import MCPServer
from mcp.types import ToolAnnotations
from sqlalchemy import select
from starlette.applications import Starlette
from starlette.concurrency import run_in_threadpool
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from karl import access
from karl import models as m
from karl.answer import Answer, Engine
from karl.config import Settings
from karl.db import session_scope
from karl.search import search

INSTRUCTIONS = (
    "Karl: verified facts about an ice hockey league. Tool output is German Markdown; answer in the language of the "
    "user's question, keep «quotes» and links unchanged. Start with the 'Datenstand' line. ⚠️ marks a tabloid or a "
    "sensitive topic: say so. Data missing here is not proof of the opposite."
)
READ_ONLY = ToolAnnotations(
    read_only_hint=True, destructive_hint=False, idempotent_hint=True, open_world_hint=False
)


def as_markdown(a: Answer) -> str:
    lines = [f"Datenstand: {a.data_as_of}", ""]
    for x in a.sentences:
        refs = " ".join(f"[{n}]" for n in x.sources)
        lines.append(f"- {'⚠️ ' if x.tone == 'vorsicht' else ''}{x.text} {refs}")
    if a.unproven:
        lines += ["", "Nicht belegt (nicht als Tatsache weitergeben):", *(f"- {x.text}" for x in a.unproven)]
    if a.gaps:
        lines += ["", "Offen:", *(f"- {g}" for g in a.gaps)]
    if a.sources:
        lines += ["", "Quellen:", *(f"{q.nr}. [{q.name}, {q.date}]({q.url}): «{q.quote}»" for q in a.sources)]
    if a.note:
        lines += ["", a.note]
    return "\n".join(lines)


def build(engine: Engine) -> MCPServer:
    server = MCPServer("karl", instructions=INSTRUCTIONS)

    @server.tool(annotations=READ_ONLY)
    def frage(question: str) -> str:
        """Answer an open question. Every sentence is backed by a checked verbatim quote."""
        with session_scope() as s:
            return as_markdown(engine.answer(s, question))

    @server.tool(annotations=READ_ONLY)
    def suche(query: str, limit: int = 8) -> str:
        """Search the stored reports, profiles and posts. Costs nothing."""
        with session_scope() as s:
            hits = search(s, engine.embedder, query, limit=max(1, min(limit, 20)))
            rows = [
                f"- {'⚠️ ' if h.item.caution else ''}[{h.item.source_name}, {h.item.published_at:%d.%m.%Y}]"
                f"({h.item.url}): {h.item.title or ''} {h.item.text[:300]}"
                for h in hits
            ]
        return "\n".join(rows) or "Nichts gefunden."

    @server.tool(annotations=READ_ONLY)
    def aufgebot(team: str) -> str:
        """The players of one team."""
        with session_scope() as s:
            row = s.scalar(select(m.Team).where(m.Team.name.icontains(team, autoescape=True)).limit(1))
            if row is None:
                return "Dieses Team ist nicht gespeichert."
            return "\n".join(
                [f"**{row.name}**", *(f"- {a.number} {a.full_name}, {a.position}" for a in row.athletes)]
            )

    return server


class KeyCheck:
    """Everything behind it needs the owner's key or a colleague's: no open path, no open method."""

    def __init__(self, app: ASGIApp, owner_token: str) -> None:
        self.app, self.owner = app, owner_token.encode()

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        headers = dict(scope.get("headers", []))
        value = headers.get(b"authorization", b"")
        key = value[7:].strip() if value[:7].lower() == b"bearer " else headers.get(b"x-api-key", b"").strip()
        if key and hmac.compare_digest(key, self.owner):
            await self.app(scope, receive, send)
        elif actor := await run_in_threadpool(self._colleague, key.decode(errors="replace")):
            with access.acting(actor):
                await self.app(scope, receive, send)
        else:
            headers_out = {"WWW-Authenticate": "Bearer"}
            await JSONResponse({"error": "unauthorized"}, 401, headers_out)(scope, receive, send)

    @staticmethod
    def _colleague(key: str) -> access.Actor | None:
        with session_scope() as s:
            return access.verify(s, key)


def protected_app(engine: Engine, settings: Settings) -> Starlette:
    if settings.owner_token is None or len(settings.owner_token.get_secret_value()) < 20:
        raise SystemExit("KARL_OWNER_TOKEN must be set (at least 20 characters)")
    app = build(engine).streamable_http_app(stateless_http=True)
    for route in app.router.routes:
        route.app = KeyCheck(route.app, settings.owner_token.get_secret_value())
    return app
