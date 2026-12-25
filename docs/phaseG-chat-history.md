# Phase G — Persistent assistant conversations

## Delivered

- `conversation_messages` table with user/assistant role, content, timestamps and structured response metadata.
- Every successful `/chat` response persists the user's message and assistant response in the same database transaction as the chat audit event.
- `GET /api/v1/conversations` lists only the authenticated user's conversations, newest activity first.
- `GET /api/v1/conversations/{id}/messages` returns a transcript only when the authenticated user owns the conversation.
- `DELETE /api/v1/conversations/{id}` deletes only the authenticated user's conversation; database cascade removes transcript rows.
- Frontend history sidebar supports creating a new chat, reopening previous chats, viewing citations/statuses and deleting conversations.
- Last assistant context is restored from saved metadata so an outstanding confirmation remains visible after reopening.

## Security and data handling

- Conversation ownership is checked in every read/delete endpoint. A non-owner receives 404 rather than confirmation that the conversation exists.
- Messages are not exposed in the general audit log. The transcript is available only through authenticated owner-scoped endpoints.
- Transcript metadata stores route, status, citations, summary and task context. Treat this as employee data. Define a retention period and deletion policy before production use.

## Migration

Migration `0006_conversation_messages.py` follows `0005` and is applied with `uv run alembic upgrade head`.

## Verification status for this handoff

- Python source and migration compile successfully with `compileall`.
- Automated backend and frontend suites could not be executed in the build environment because package registries were unreachable (DNS/network failure during `uv sync` and `npm ci`). Run the commands in the root README on the development machine before merging/deploying.
- No production database was changed. Apply the migration locally first, then in the deployment environment after backup.
