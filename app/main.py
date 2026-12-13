"""App entry point: builds the FastAPI app from the area routers.

Layout (see docs/DEVELOPMENT.md):
  core/      settings, database, migrations
  ai/        Gemini calls, data shapes, prompt text
  learning/  scenarios and learner memory
  voice/     local text-to-speech
  system/    in-app updates
  api/       HTTP routes, one file per area
  static/    web UI
"""
from __future__ import annotations

from contextlib import asynccontextmanager, closing

from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from .api import conversation, learning, system, voice
from .core import config, db
from .system import updater

STATIC_DIR = config.APP_DIR / "app" / "static"


class NoCacheStatic(StaticFiles):
    """Always revalidate UI files so the browser never runs old code after an update."""

    async def get_response(self, path, scope):
        response = await super().get_response(path, scope)
        response.headers["Cache-Control"] = "no-cache"
        return response


@asynccontextmanager
async def lifespan(_app: FastAPI):
    updater.remove_obsolete_files()
    with closing(db.connect()) as conn:
        db.migrate(conn)
    yield


app = FastAPI(title="German Voice Tutor", lifespan=lifespan)
app.mount("/static", NoCacheStatic(directory=STATIC_DIR), name="static")
for module in (system, conversation, learning, voice):
    app.include_router(module.router)


@app.get("/")
def index():
    return FileResponse(STATIC_DIR / "index.html", headers={"Cache-Control": "no-store"})
