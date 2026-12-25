# Baseline report
Run: 2026-12-25 17:06

## Repository
HEAD: fatal: not a git repository (or any of the parent directories): .git
Uncommitted files: 1


## Docker compose up : PASS (exit 0)
```ndocker :  Container corpora-ai-db-1 Running 
At D:\Projects\corpora-ai\scripts\baseline.ps1:55 char:38
+   Run-Step "Docker compose up" "." { docker compose up -d }
+                                      ~~~~~~~~~~~~~~~~~~~~
    + CategoryInfo          : NotSpecified: ( Container corpora-ai-db-1 
    Running :String) [], RemoteException
    + FullyQualifiedErrorId : NativeCommandError
```

## Database is healthy : PASS (exit 0)
```nNAME              IMAGE                    COMMAND                  SERVICE   CREATED      STATUS                 PORTS
corpora-ai-db-1   pgvector/pgvector:pg17   "docker-entrypoint.sGÇª"   db        8 days ago   Up 3 hours (healthy)   127.0.0.1:5433->5432/tcp
```

## Backend: uv sync --locked : PASS (exit 0)
```nuv : Resolved 84 packages in 2ms
At D:\Projects\corpora-ai\scripts\baseline.ps1:61 char:50
+ Run-Step "Backend: uv sync --locked" "backend" { uv sync --locked }
+                                                  ~~~~~~~~~~~~~~~~
    + CategoryInfo          : NotSpecified: (Resolved 84 packages in 2m 
   s:String) [], RemoteException
    + FullyQualifiedErrorId : NativeCommandError
Checked 81 packages in 8ms
```

## Backend: ruff check : FAIL (exit 1)
```n6   | import uuid
    - from datetime import datetime, timezone
7   + from datetime import datetime, timezone, UTC
8   | from typing import Annotated, Any, Literal
--------------------------------------------------------------------------------
186 |         if conversation is not None:
    -             conversation.updated_at = datetime.now(timezone.utc)
187 +             conversation.updated_at = datetime.now(UTC)
188 |         session.flush()
    |
Found 1 error.
[*] 1 fixable with `--fix`.
```

## Backend: ruff format --check : FAIL (exit 1)
```n408 +         f"/api/v1/conversations/{conversation_id}/messages",
409 +         headers=auth(client, "arjun@nexora.example"),
410 |     )
--------------------------------------------------------------------------------
419 |     assert deleted.status_code == 204
    -     missing = client.get(f"/api/v1/conversations/{conversation_id}/messages", headers=auth(client, NEHA))
420 +     missing = client.get(
421 +         f"/api/v1/conversations/{conversation_id}/messages", headers=auth(client, NEHA)
422 +     )
423 |     assert missing.status_code == 404
    |
4 files would be reformatted, 103 files already formatted
```

## Backend: alembic upgrade head : PASS (exit 0)
```n
```

## Backend: alembic check (models match migrations) : FAIL (exit -1)
```nFAILED: New upgrade operations detected: [('remove_index', Index('checkpoints_thread_id_idx', Column('thread_id', TEXT(), table=<checkpoints>, primary_key=True, nullable=False))), ('remove_table', Table('checkpoints', MetaData(), Column('thread_id', TEXT(), table=<checkpoints>, primary_key=True, nullable=False), Column('checkpoint_ns', TEXT(), table=<checkpoints>, primary_key=True, nullable=False, server_default=DefaultClause(<sqlalchemy.sql.elements.TextClause object at 0x000002651C099D00>, for_update=False)), Column('checkpoint_id', TEXT(), table=<checkpoints>, primary_key=True, nullable=False), Column('parent_checkpoint_id', TEXT(), table=<checkpoints>), Column('type', TEXT(), table=<checkpoints>), Column('checkpoint', JSONB(astext_type=Text()), table=<checkpoints>, nullable=False), Column('metadata', JSONB(astext_type=Text()), table=<checkpoints>, nullable=False, server_default=DefaultClause(<sqlalchemy.sql.elements.TextClause object at 0x000002651C09B260>, for_update=False)), schema=None)), ('remove_index', Index('checkpoint_blobs_thread_id_idx', Column('thread_id', TEXT(), table=<checkpoint_blobs>, primary_key=True, nullable=False))), ('remove_table', Table('checkpoint_blobs', MetaData(), Column('thread_id', TEXT(), table=<checkpoint_blobs>, primary_key=True, nullable=False), Column('checkpoint_ns', TEXT(), table=<checkpoint_blobs>, primary_key=True, nullable=False, server_default=DefaultClause(<sqlalchemy.sql.elements.TextClause object at 0x000002651C09B740>, for_update=False)), Column('channel', TEXT(), table=<checkpoint_blobs>, primary_key=True, nullable=False), Column('version', TEXT(), table=<checkpoint_blobs>, primary_key=True, nullable=False), Column('type', TEXT(), table=<checkpoint_blobs>, nullable=False), Column('blob', BYTEA(), table=<checkpoint_blobs>), schema=None)), ('remove_index', Index('checkpoint_writes_thread_id_idx', Column('thread_id', TEXT(), table=<checkpoint_writes>, primary_key=True, nullable=False))), ('remove_table', Table('checkpoint_writes', MetaData(), Column('thread_id', TEXT(), table=<checkpoint_writes>, primary_key=True, nullable=False), Column('checkpoint_ns', TEXT(), table=<checkpoint_writes>, primary_key=True, nullable=False, server_default=DefaultClause(<sqlalchemy.sql.elements.TextClause object at 0x000002651C09BDA0>, for_update=False)), Column('checkpoint_id', TEXT(), table=<checkpoint_writes>, primary_key=True, nullable=False), Column('task_id', TEXT(), table=<checkpoint_writes>, primary_key=True, nullable=False), Column('idx', INTEGER(), table=<checkpoint_writes>, primary_key=True, nullable=False), Column('channel', TEXT(), table=<checkpoint_writes>, nullable=False), Column('type', TEXT(), table=<checkpoint_writes>), Column('blob', BYTEA(), table=<checkpoint_writes>, nullable=False), Column('task_path', TEXT(), table=<checkpoint_writes>, nullable=False, server_default=DefaultClause(<sqlalchemy.sql.elements.TextClause object at 0x000002651C09BFE0>, for_update=False)), schema=None)), ('remove_table', Table('checkpoint_migrations', MetaData(), Column('v', INTEGER(), table=<checkpoint_migrations>, primary_key=True, nullable=False), schema=None)), [('modify_type', None, 'conversation_messages', 'content', {'existing_nullable': False, 'existing_server_default': False, 'existing_comment': None}, TEXT(), String())]]
```

## Backend: pytest : PASS (exit 0)
```n........................................................................ [ 34%]
........................................................................ [ 69%]
................................................................         [100%]
208 passed in 143.52s (0:02:23)
```

## Frontend: npm ci : PASS (exit 0)
```n    + CategoryInfo          : NotSpecified: (npm warn deprec... impleme 
   ntation:String) [], RemoteException
    + FullyQualifiedErrorId : NativeCommandError
npm warn deprecated eslint@9.39.5: This version is no longer supported. 
Please see https://eslint.org/version-support for other options.
added 286 packages, and audited 287 packages in 48s
72 packages are looking for funding
  run `npm fund` for details
5 vulnerabilities (1 moderate, 2 high, 2 critical)
To address all issues (including breaking changes), run:
  npm audit fix --force
Run `npm audit` for details.
```

## Frontend: typecheck : PASS (exit 0)
```n> typecheck
> tsc --noEmit
```

## Frontend: lint : PASS (exit 0)
```n> lint
> eslint src
```

## Frontend: tests : PASS (exit 0)
```nnode_modules\react-dom\cjs\react-dom.development.js:24917:7)
    at commitPassiveMountEffects (D:\Projects\corpora-ai\frontend\node_m
odules\react-dom\cjs\react-dom.development.js:24905:3)
    at flushPassiveEffectsImpl (D:\Projects\corpora-ai\frontend\node_mod
ules\react-dom\cjs\react-dom.development.js:27078:3) [90mundefined[39m
 [32mG£ô[39m src/PhaseD.test.tsx [2m([22m[2m2 tests[22m[2m)[22m[32m 265[2mms[22m[39m
 [32mG£ô[39m src/Screens.test.tsx [2m([22m[2m3 tests[22m[2m)[22m[33m 548[2mms[22m[39m
   [33m[2mG£ô[22m[39m a document preview is shown as plain text [33m 304[2mms[22m[39m
[2m Test Files [22m [1m[32m6 passed[39m[22m[90m (6)[39m
[2m      Tests [22m [1m[32m13 passed[39m[22m[90m (13)[39m
[2m   Start at [22m 17:10:08
[2m   Duration [22m 4.21s[2m (transform 858ms, setup 0ms, collect 4.74s, tests 1.63s, environment 11.58s, prepare 1.52s)[22m
```

## Frontend: production build : PASS (exit 0)
```n[2mdist/[22m[32massets/geist-mono-latin-ext-wght-normal-Bwz-egvJ.woff2      [39m[1m[2m 14.70 kB[22m[1m[22m
[2mdist/[22m[32massets/inter-tight-cyrillic-wght-normal-BS41q_Tv.woff2      [39m[1m[2m 17.00 kB[22m[1m[22m
[2mdist/[22m[32massets/inter-tight-greek-wght-normal-sS1B39LI.woff2         [39m[1m[2m 22.19 kB[22m[1m[22m
[2mdist/[22m[32massets/geist-mono-latin-wght-normal-XN7g48iV.woff2          [39m[1m[2m 23.13 kB[22m[1m[22m
[2mdist/[22m[32massets/inter-tight-cyrillic-ext-wght-normal-okcGN4Nq.woff2  [39m[1m[2m 26.66 kB[22m[1m[22m
[2mdist/[22m[32massets/newsreader-latin-ext-wght-normal-C-3rgBeH.woff2      [39m[1m[2m 36.24 kB[22m[1m[22m
[2mdist/[22m[32massets/inter-tight-latin-wght-normal-DX-nOvPD.woff2         [39m[1m[2m 44.87 kB[22m[1m[22m
[2mdist/[22m[32massets/newsreader-latin-wght-normal-CCVVNp6i.woff2          [39m[1m[2m 58.08 kB[22m[1m[22m
[2mdist/[22m[32massets/inter-tight-latin-ext-wght-normal-B4u9PlvR.woff2     [39m[1m[2m 89.80 kB[22m[1m[22m
[2mdist/[22m[35massets/index-BmcV9vOt.css                                   [39m[1m[2m 36.85 kB[22m[1m[22m[2m Göé gzip:  8.57 kB[22m
[2mdist/[22m[36massets/index-Cu8n9W5u.js                                    [39m[1m[2m266.47 kB[22m[1m[22m[2m Göé gzip: 88.03 kB[22m
[32mG£ô built in 3.66s[39m
```

# Summary
```n
Check                                            Result Note            
-----                                            ------ ----            
Git state                                        FAIL   1 uncommitted...
No .env tracked                                  PASS                   
No API keys in tracked files                     FAIL   pattern scan ...
Docker compose up                                PASS   exit 0          
Database is healthy                              PASS   exit 0          
Backend: uv sync --locked                        PASS   exit 0          
Backend: ruff check                              FAIL   exit 1          
Backend: ruff format --check                     FAIL   exit 1          
Backend: alembic upgrade head                    PASS   exit 0          
Backend: alembic check (models match migrations) FAIL   exit -1         
Backend: pytest                                  PASS   exit 0          
Frontend: npm ci                                 PASS   exit 0          
Frontend: typecheck                              PASS   exit 0          
Frontend: lint                                   PASS   exit 0          
Frontend: tests                                  PASS   exit 0          
Frontend: production build                       PASS   exit 0          
Live health check                                PASS   environment: ...



```
