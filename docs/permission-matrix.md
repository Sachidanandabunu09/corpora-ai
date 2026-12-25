# Role-permission matrix

Status: draft, awaiting approval.

## Roles

A user can hold several roles. Everyone has `employee`.

| Role | Purpose |
|---|---|
| `employee` | Own records and general company information |
| `manager` | Decides requests from direct reports |
| `hr_staff` | Reads HR records and maintains HR documents |
| `it_support` | Handles tickets and IT documents |
| `system_admin` | Manages accounts, roles and audit logs |

## Scopes

`own` = the user's records, `team` = direct reports, `all` = everyone, `-` = denied.

| Permission | employee | manager | hr_staff | it_support | system_admin |
|---|---|---|---|---|---|
| `policy:read` (general) | all | all | all | all | all |
| `hr_doc:read` (restricted) | - | - | all | - | - |
| `it_doc:read` (restricted) | - | - | - | all | - |
| `hr_doc:manage` | - | - | all | - | - |
| `it_doc:manage` | - | - | - | all | - |
| `profile:read` | own | team | all | - | all |
| `leave_balance:read` | own | team | all | - | - |
| `leave:create` | own | - | - | - | - |
| `leave:read` | own | team | all | - | - |
| `leave:approve` | - | team | - | - | - |
| `ticket:create` | own | - | - | - | - |
| `ticket:read` | own | - | - | all | - |
| `ticket:update` | - | - | - | all | - |
| `access:request` | own | - | - | - | - |
| `access:approve` (step 1) | - | team | - | - | - |
| `access:fulfil` (step 2) | - | - | - | all | - |
| `user:manage` | - | - | - | - | all |
| `audit:read` | - | - | - | - | all |

## Rules

1. Anything not listed is denied.
2. A user's permissions are the union of their roles. The widest scope wins.
3. Nobody approves or fulfils their own request.
4. A manager's own leave goes to that manager's manager. With no manager set, the request cannot be submitted.
5. `system_admin` manages accounts but cannot read leave records or restricted documents.
6. Permissions are checked in the backend on every call, not only in the interface.
