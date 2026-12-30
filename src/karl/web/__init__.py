"""The web app: ask, and see for every sentence where it comes from."""

from __future__ import annotations

from pathlib import Path

from sqlalchemy import select
from starlette.applications import Starlette
from starlette.exceptions import HTTPException
from starlette.requests import Request
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles
from starlette.templating import Jinja2Templates

from karl import models as m
from karl.answer import Engine
from karl.db import session_scope

HERE = Path(__file__).parent
EXAMPLES = [
    "Wie hat Mira Falkensteig gegen Tannwil gespielt?",
    "Wer fehlt Murbach verletzt?",
    "Wechselt Jorina Talwinkel den Verein?",
    "Was macht Zoé Brühlacker neben dem Eishockey?",
]


def create_app(engine: Engine) -> Starlette:
    templates = Jinja2Templates(HERE / "templates")
    templates.env.globals["demo_mode"] = engine.settings.demo_mode

    def home(request: Request):
        question = request.query_params.get("frage", "").strip()
        with session_scope() as s:
            answer = engine.answer(s, question) if question else None
            teams = [
                (t.name, [(a.id, a.full_name, a.number, a.position) for a in t.athletes])
                for t in s.scalars(select(m.Team).order_by(m.Team.name))
            ]
        context = {"question": question, "answer": answer, "teams": teams, "examples": EXAMPLES}
        return templates.TemplateResponse(request, "home.html", context)

    def person(request: Request):
        with session_scope() as s:
            athlete = s.get(m.Athlete, request.path_params["id"])
            if athlete is None:
                raise HTTPException(404)
            items = s.scalars(
                select(m.Item)
                .join(m.ItemAthlete)
                .where(m.ItemAthlete.athlete_id == athlete.id)
                .order_by(m.Item.published_at.desc())
            ).all()
            return templates.TemplateResponse(request, "person.html", {"athlete": athlete, "items": items})

    return Starlette(
        routes=[
            Route("/", home),
            Route("/person/{id:int}", person),
            Mount("/static", StaticFiles(directory=HERE / "static")),
        ]
    )
