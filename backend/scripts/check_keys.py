"""Check that the Gemini, Groq and Neon credentials in backend/.env work."""

from pathlib import Path

import httpx
import psycopg
from dotenv import dotenv_values

env = dotenv_values(Path(__file__).resolve().parents[1] / ".env")


def list_models(url: str, headers: dict[str, str], key: str, field: str) -> str:
    response = httpx.get(url, headers=headers, timeout=20)
    response.raise_for_status()
    return ", ".join(item[field] for item in response.json()[key])


def gemini() -> str:
    return list_models(
        "https://generativelanguage.googleapis.com/v1beta/models?pageSize=100",
        {"x-goog-api-key": env["GEMINI_API_KEY"]},
        "models",
        "name",
    )


def groq() -> str:
    return list_models(
        "https://api.groq.com/openai/v1/models",
        {"Authorization": f"Bearer {env['GROQ_API_KEY']}"},
        "data",
        "id",
    )


def neon() -> str:
    with psycopg.connect(env["DATABASE_URL"], connect_timeout=20) as connection:
        connection.execute("CREATE EXTENSION IF NOT EXISTS vector")
        return "connected, pgvector enabled"


for name, check in [("Gemini", gemini), ("Groq", groq), ("Neon", neon)]:
    try:
        print(f"[OK] {name}: {check()}\n")
    except Exception as error:  # report every service, even if one fails
        print(f"[FAIL] {name}: {type(error).__name__}: {error}\n")
