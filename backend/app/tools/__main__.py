"""Run the MCP server over stdio for an external MCP client.

    CORPORA_TOKEN=<token from POST /api/v1/auth/login> uv run python -m app.tools

The token decides who the tools act as, and it expires like any other login.
"""

import os
import sys
import uuid

from app.adapters.db.session import SessionLocal
from app.core.security import decode_access_token
from app.tools.server import build_server


def main() -> int:
    subject = decode_access_token(os.environ.get("CORPORA_TOKEN", ""))
    if subject is None:
        print("Set CORPORA_TOKEN to a valid, unexpired login token.", file=sys.stderr)
        return 1
    build_server(SessionLocal, uuid.UUID(subject)).run("stdio")
    return 0


if __name__ == "__main__":
    sys.exit(main())
