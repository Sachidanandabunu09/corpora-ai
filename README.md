# CORPORA AI

Secure multi-agent HR and IT assistant for a simulated company.

## Run the backend

Requires Python 3.12+ and [uv](https://docs.astral.sh/uv/).

    cd backend
    uv sync
    uv run uvicorn app.main:app --reload

Open http://127.0.0.1:8000/api/v1/health (API docs at /docs).
For container build, explicit migrations, policy ingestion and readiness probes, see
[DEPLOYMENT.md](DEPLOYMENT.md).

## Test and lint

    cd backend
    uv run pytest
    uv run ruff check .

## MCP tools

The backend exposes leave balance, own leave requests, ticket status and ticket creation over
MCP. To connect an external MCP client over stdio, run this from `backend` with a login token:

    $env:CORPORA_TOKEN = "<access_token from POST /api/v1/auth/login>"
    uv run python -m app.tools

`create_ticket` only accepts an action the employee has already confirmed.

## First administrator

    cd backend
    uv run python -m app.cli create-admin you@example.com "Your Name"

The command asks for the password. It uses `DATABASE_URL`, and works in production.

## Conversation history (Phase G)

The assistant now saves each user prompt and assistant response in PostgreSQL. Signed-in users can list their own conversations, reopen a transcript (including answer citations and the last pending confirmation context), and delete a conversation. Conversation access is owner-scoped on the server; knowing another conversation UUID does not grant access.

Apply the new migration before running the updated application:

```powershell
cd D:\Projects\corpora-ai\backend
uv run alembic upgrade head
uv run pytest
```

Then install/build the frontend:

```powershell
cd D:\Projects\corpora-ai\frontend
npm ci
npm run lint
npm run typecheck
npm test
npm run build
```

The transcript is stored in the same database as the rest of CORPORA. Deleting a conversation deletes its messages through the database foreign-key cascade. Establish an organization-specific retention period before using real employee data; the demo currently retains conversations until the employee deletes them or an administrator applies a retention policy.
