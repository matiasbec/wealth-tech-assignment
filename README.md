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

## Development checks

Use uv with Python 3.14. The unit tests run without Docker.

```sh
uv sync --locked
uv run ruff format --check .
uv run ruff check .
uv run mypy
uv run pytest
```
