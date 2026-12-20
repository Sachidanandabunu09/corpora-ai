"""Command line tasks.

Load the sample data:      uv run python -m app.cli seed
Check models and embeddings: uv run python -m app.cli smoke
"""

import math
import sys

from app.adapters.db.seed import seed
from app.adapters.db.session import SessionLocal
from app.adapters.factory import ConfigError, build_chat_model, build_embedder
from app.core.config import settings
from app.domain.ports import ChatMessage, ProviderError

USAGE = "Usage: python -m app.cli seed|smoke"


def run_seed() -> int:
    if settings.environment == "production":
        print("Refusing to load sample users into a production environment.")
        return 1
    if not settings.seed_password:
        print("Set SEED_PASSWORD in backend/.env (at least 12 characters) and run again.")
        return 1
    with SessionLocal() as session:
        seed(session, settings.seed_password)
    print("Seeded sample users and leave balances.")
    return 0


def _cosine(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b, strict=True))
    return dot / (math.sqrt(sum(x * x for x in a)) * math.sqrt(sum(y * y for y in b)))


def run_smoke() -> int:
    """One real call per chat provider and a small embedding test. Costs a few free-tier calls."""
    failures = 0
    for name in (n.strip() for n in settings.chat_providers.split(",") if n.strip()):
        try:
            model = build_chat_model(settings.model_copy(update={"chat_providers": name}))
            reply = model.generate(
                [ChatMessage("user", "Reply with the single word: ready")], max_tokens=512
            )
            print(
                f"[OK] chat {reply.provider}/{reply.model}: {reply.text.strip()[:60]!r} "
                f"({reply.input_tokens} in, {reply.output_tokens} out, {reply.latency_ms} ms)"
            )
        except (ConfigError, ProviderError) as error:
            failures += 1
            print(f"[FAIL] chat {name}: {error}")
    try:
        embedder = build_embedder(settings)
        query = embedder.embed_query("How many days of annual leave do I get?")
        related, unrelated = embedder.embed_documents(
            [
                "Full-time employees get 20 days of annual leave per calendar year.",
                "Passwords must be at least 14 characters and use multi-factor authentication.",
            ]
        )
        good, bad = _cosine(query, related), _cosine(query, unrelated)
        verdict = "OK" if len(query) == embedder.dimensions and good > bad else "FAIL"
        failures += verdict == "FAIL"
        print(
            f"[{verdict}] embeddings {settings.embedding_model}: {len(query)} dimensions, "
            f"related {good:.3f} vs unrelated {bad:.3f}"
        )
    except (ConfigError, ProviderError) as error:
        failures += 1
        print(f"[FAIL] embeddings: {error}")
    return 1 if failures else 0


def main(argv: list[str]) -> int:
    commands = {"seed": run_seed, "smoke": run_smoke}
    if len(argv) != 1 or argv[0] not in commands:
        print(USAGE)
        return 2
    return commands[argv[0]]()


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
