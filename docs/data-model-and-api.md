# Data model and API contract

Status: draft, awaiting approval. Follows `permission-matrix.md`.

## Conventions

- IDs are UUIDs. Times are UTC (`timestamptz`).
- Status fields are text with a database check constraint.
- Every table has `created_at`; tables that change also have `updated_at`.

## Tables

| Table | Columns | Notes |
|---|---|---|
| `users` | id, email, full_name, password_hash, department, manager_id, is_active | email unique; manager_id references users |
| `user_roles` | user_id, role | unique pair |
| `leave_balances` | id, user_id, leave_type, year, total_days, used_days | unique (user_id, leave_type, year) |
| `leave_requests` | id, user_id, leave_type, start_date, end_date, days, reason, status, decided_by, decided_at, idempotency_key | status: pending, approved, rejected, cancelled |
| `tickets` | id, user_id, title, description, priority, status, assignee_id, idempotency_key | status: open, in_progress, resolved, closed |
| `access_requests` | id, user_id, resource, justification, status, approved_by, fulfilled_by, idempotency_key | status: pending_manager, pending_it, fulfilled, rejected |
| `conversations` | id, user_id, title | owner-only |
| `pending_actions` | id, user_id, conversation_id, action, params, params_hash, status, expires_at | awaits employee confirmation |
| `documents` | id, title, source_path, department, visibility, version, is_current | visibility: general, hr, it |
| `document_chunks` | id, document_id, position, content, embedding | vector size set with the embedding model |
| `audit_logs` | id, actor_id, action, target_type, target_id, outcome, details, request_id | append-only |

`idempotency_key` is unique per user in each table that has it.

## API (`/api/v1`)

| Method and path | Purpose | Permission |
|---|---|---|
| `GET /health` | Health check | public |
| `POST /auth/login` | Get an access token | public |
| `GET /me` | Current user and roles | signed in |
| `POST /chat` | Send a message, stream the reply | signed in |
| `POST /actions/{id}/confirm` | Confirm a pending action | owner |
| `POST /actions/{id}/cancel` | Cancel a pending action | owner |
| `GET /leave/balances` | Leave balances | `leave_balance:read` |
| `GET /leave/requests` | List leave requests | `leave:read` |
| `POST /leave/requests` | Apply for leave | `leave:create` |
| `POST /leave/requests/{id}/decision` | Approve or reject | `leave:approve` |
| `GET /tickets` | List tickets | `ticket:read` |
| `POST /tickets` | Create a ticket | `ticket:create` |
| `PATCH /tickets/{id}` | Update a ticket | `ticket:update` |
| `GET /access-requests` | List the requests the user may see | signed in |
| `POST /access-requests` | Request access | `access:request` |
| `POST /access-requests/{id}/decision` | Manager decision | `access:approve` |
| `POST /access-requests/{id}/fulfil` | IT fulfils | `access:fulfil` |
| `GET /documents` | List readable documents | by visibility |
| `POST /documents` | Upload a document | `hr_doc:manage` or `it_doc:manage` |
| `GET /users` | List user profiles | `profile:read` |
| `POST /users` | Create a user | `user:manage` |
| `PATCH /users/{id}` | Change roles or status | `user:manage` |
| `GET /audit-logs` | Read the audit trail | `audit:read` |

## Rules

1. The user comes from the token. Request bodies never accept a `user_id` for the acting user.
2. List endpoints return only records within the caller's scope (own, team or all).
3. Create requests require an `Idempotency-Key` header.
4. A pending action runs once, only before it expires, with the stored parameters.
5. Deciding a request that is no longer pending returns `409`.
6. Leave balance is checked at submission and again at approval. Approval updates the request and balance in one transaction.

## Errors

    {"error": {"code": "forbidden", "message": "You cannot approve this request."}}

`401` not signed in, `403` not permitted, `404` not found or not visible, `409` conflicting state, `422` invalid input.

## MCP tools

Each server is bound to one signed-in employee; no tool takes a user ID. Every call rechecks the
permission and is audited as `mcp.<tool>`.

| Tool | Purpose | Permission |
|---|---|---|
| `get_leave_balance` | Own leave balances | `leave_balance:read` |
| `list_my_leave_requests` | Own latest leave requests | `leave:read` |
| `get_ticket_status` | Own latest tickets | `ticket:read` |
| `create_ticket` | Raise the ticket of a confirmed pending action | `ticket:create` |

## Added in Phase 5

| Method and path | Purpose | Permission |
|---|---|---|
| `GET /approvals` | Leave and access requests waiting for you | approver or fulfiller |
| `POST /access-requests/{id}/fulfil` | Body `{"decision": "fulfil" or "reject"}` | `access:fulfil` |
| `POST /documents` | JSON `{"filename", "content"}`; the same file name makes a new version | `hr_doc:manage` or `it_doc:manage` |

Administrators cannot change their own roles or deactivate themselves.
