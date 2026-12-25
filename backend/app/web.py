"""Serves the built web interface from the same app as the API."""

from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

_BACKEND = Path(__file__).resolve().parents[1]
# The first is where the container puts the build, the second is a local `npm run build`.
CANDIDATES = (_BACKEND / "static", _BACKEND.parent / "frontend" / "dist")


def mount_frontend(app: FastAPI, candidates: tuple[Path, ...] = CANDIDATES) -> None:
    """Call after the API routes, so they take priority. Does nothing without a build."""
    for directory in candidates:
        if (directory / "index.html").is_file():
            app.mount("/", StaticFiles(directory=directory, html=True), name="web")
            return
