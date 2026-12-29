# Deployment

The production image is built from the repository root. It builds the React app and serves it
from FastAPI on the same origin. `backend/Dockerfile` builds a backend-only image. Both images
include Alembic migrations and policy Markdown files. The root `.dockerignore` excludes local
environment files and development dependencies from both build contexts.

Build the backend-only image, if a separate API image is preferred, with
`docker build -f backend/Dockerfile -t corpora-backend .` from the repository root.

## Configuration

Create `backend/.env` from `backend/.env.example` and provide the application configuration and
secrets, including `GEMINI_API_KEY`, `GROQ_API_KEY`, `DATABASE_URL`, and `JWT_SECRET`. Set
`ENVIRONMENT=production`, a random `JWT_SECRET` of at least 32 characters, a PostgreSQL
`DATABASE_URL`, and credentials for every configured chat provider. Gemini credentials are
required for embeddings. The application rejects incomplete production configuration at startup.
Keep the file out of source control and restrict access to it.

Compose loads `backend/.env` into the `migrate` and `api` containers through `env_file`. A
project-root `.env` file, if present, is read by the Compose CLI only for interpolation variables
such as `PORT`, `APP_PORT`, and `APP_BIND_ADDRESS`; it is not the application configuration file.
The base Compose file does not start a database and does not hardcode a database URL; use a
managed PostgreSQL service in production and put its URL in `backend/.env` (or provide it
through the deployment platform's environment variables when running the image directly). The
local overlay supplies the local `db` service and its local-only `DATABASE_URL` override.
`ENVIRONMENT` is normalized and must be `local` or `production`.

## First deployment and upgrades

Run migrations explicitly before starting the application. Do not rely on application startup
to mutate the schema:

```sh
docker compose --profile tools run --rm migrate
```

For local PostgreSQL, use the local overlay. Its `depends_on` health conditions gate both the
migration and API services on PostgreSQL readiness; `--wait` also makes the initial database
startup command wait for its healthcheck:

```sh
docker compose -f docker-compose.yml -f docker-compose.local.yml up -d --wait db
docker compose -f docker-compose.yml -f docker-compose.local.yml --profile tools run --rm migrate
```

The migration service runs `alembic upgrade head` from the same image and environment as the
application. Back up production data before schema upgrades.

## Policy provisioning

The images include `data/policies`. After migrations and before enabling traffic, run the
idempotent ingestion command:

```sh
docker compose run --rm api python -m app.cli ingest
```

For local PostgreSQL, add `-f docker-compose.local.yml` to that command as well.

This embeds changed Markdown files and updates PostgreSQL; unchanged files are skipped. Run it
again after policy changes. It requires the configured Gemini embedding credentials and a
reachable database. Do not run the sample `seed` command in production. Create the first
administrator interactively:

```sh
docker compose run --rm api python -m app.cli create-admin EMAIL "Full Name"
```

Then start or update the API/frontend image:

```sh
docker compose up -d --build api
```

For local PostgreSQL, use both Compose files. The production Compose port mapping defaults to
loopback; set `APP_BIND_ADDRESS=0.0.0.0` only when a network load balancer or firewall is
configured to control external access. `PORT` sets the container port, and the mapping and
healthcheck use that same value.

The combined image serves the frontend and API from one origin. For a platform-managed
deployment, publish the root Dockerfile image, provide the same environment, run the migration
step as a one-off release job, ingest policies as a one-off job, then roll out the API image.

## Probes

`GET /api/v1/health` remains a lightweight liveness response. `GET /api/v1/ready` is the
readiness probe: it checks PostgreSQL connectivity, that the applied Alembic revision matches
the image, and that chat/embedding providers can be configured, without making billable model
calls. It returns `503` with a generic body if any check fails. Use `/ready` for traffic routing,
not as a guarantee that an upstream model vendor is currently responding.

Compose's `restart: unless-stopped` restarts a container when its process exits; it does not
automatically replace a process that is still running but marked unhealthy. Production
orchestrators should use the readiness probe to remove unhealthy instances and their restart or
replacement policy to recover them.
