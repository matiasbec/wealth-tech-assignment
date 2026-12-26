# Wealth Search API

## Run locally

With Docker Compose installed, run from the repository root:

```sh
docker compose up --build
```

Compose starts PostgreSQL 18, runs Alembic to enable pgvector, then starts FastAPI.
The migration container should exit with code 0. No API key or environment file is required.

- [Swagger UI](http://localhost:8001/docs)
- [GET /health](http://localhost:8001/health) returns `{"status":"ok"}`. This is a process liveness check.
- PostgreSQL is accessible only on the Compose network. Its credentials are for local development.

To change the host port, copy `.env.example` to `.env` and set `API_PORT`.
Run `docker compose down` to stop the services and keep the database volume.

## Create a client

Send a JSON body to [POST /clients](http://localhost:8001/docs) using Swagger UI.

```json
{
  "first_name": "Jane",
  "last_name": "Doe",
  "email": "jane@example.com"
}
```

A successful request returns **201 Created** with a new UUID and the client fields.
The optional `description` defaults to `null` and `social_links` to an empty list of strings.
Blank names and malformed emails return **422**.

Clients can share an email address. To prevent accidental duplicate profiles,
PostgreSQL enforces uniqueness on the combination of first name, last name and
email, ignoring case and surrounding spaces. A duplicate returns **409 Conflict**
with `{"detail":"Client already exists"}` and leaves the original unchanged.
Two people with the same full name and shared email would also trigger this rule.
The UUID remains the client identifier.

## Development checks

Use uv with Python 3.14. The unit tests run without Docker.

```sh
uv sync --locked
uv run ruff format --check .
uv run ruff check .
uv run mypy
uv run pytest tests/unit
```

Run the full suite, including migrations and HTTP tests against an isolated
PostgreSQL database, with Docker Compose:

```sh
docker compose run --build --rm tests
docker compose --profile test stop test-db
```

The test database keeps its data in memory and discards it when stopped.
