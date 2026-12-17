# CORPORA AI

Secure multi-agent HR and IT assistant for a simulated company.

## Run the backend

Requires Python 3.12+ and [uv](https://docs.astral.sh/uv/).

    cd backend
    uv sync
    uv run uvicorn app.main:app --reload

Open http://127.0.0.1:8000/api/v1/health (API docs at /docs).

## Test and lint

    cd backend
    uv run pytest
    uv run ruff check .
