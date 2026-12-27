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

## Optional demo data

After the first build, run either command from a second terminal. Normal
startup leaves the database unchanged apart from schema migrations.

```sh
# Add 12 fictional clients with email addresses and profile descriptions.
docker compose run --rm seed --clients-only

# Add any missing demo clients and their 24 documents, including embeddings.
docker compose run --rm seed
```

The [demo dataset](scripts/data/clients.json) groups each client's documents
with their profile. The loader uses the same validation and creation logic as
the API. It matches clients by first name, last name and email, ignoring case
and surrounding spaces. For matching demo profiles, the loader fills empty
social links with fictional URLs. It skips profiles with a different description
or conflicting non-empty links. Search returns social links but does not match
against them. Document titles are unique within each demo profile. Running
the command again skips existing titles without recomputing embeddings.
Regular API uploads still allow duplicates.

Try these queries after seeding clients.

| Query | Expected demo results |
| --- | --- |
| [NevisWealth](http://localhost:8001/search?q=NevisWealth&type=client) | John Doe via `john.doe@neviswealth.com` |
| [smith.household@example.com](http://localhost:8001/search?q=smith.household%40example.com&type=client) | Daniel and Emma Smith share an inbox |
| [Alexander Wei Chen](http://localhost:8001/search?q=Alexander%20Wei%20Chen&type=client) | A full name with a compound first name |
| [ESG](http://localhost:8001/search?q=ESG&type=client) | Olivia Bennett via her profile description |

The documents include a residential utility bill, an email address change,
a payslip and a multi-passage portfolio review. They can be indexed before
document search is available.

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

## Search clients

After creating Jane, try [GET /search?q=EXAMPLE&type=client](http://localhost:8001/search?q=EXAMPLE&type=client).
A fresh database with that one client returns **200 OK** and an array like this
(the ID is generated on creation).

```json
[
  {
    "type": "client",
    "id": "4664b412-3ab4-4a3d-9265-d7a178aeb904",
    "first_name": "Jane",
    "last_name": "Doe",
    "email": "jane@example.com",
    "description": null,
    "social_links": []
  }
]
```

`q` matches first name, last name, full name (first and last joined by a
space), email or description. Surrounding query whitespace and case are
ignored. PostgreSQL's `strpos` treats `%` and `_` literally. This keeps the
query simple for a small dataset, at the cost of scanning client records.

Each client appears once, ranked by its best match. Exact matches come
first, followed by prefixes and then other substrings. Ties are ordered by
last name, first name and UUID. The API returns up to 10 clients and uses
`[]` for no matches. A missing or blank `q` or an unknown `type` returns **422**.

Omitting `type` selects `all`. Currently both `all` and `client` search clients
only, without calling the encoder. The response contract distinguishes client
and document hits by `type`. Until document retrieval is implemented,
`type=document` returns **501**.

## Create and retrieve a document

Use the client ID from the previous response in `POST /clients/{client_id}/documents`.
Send a JSON object with a title and plain text.

```json
{
  "title": "June statement",
  "content": "Electricity bill for Jane Doe.\nService address: 12 River Road, London."
}
```

The API returns **201 Created** with `id`, `client_id`, `title`, `content` and a UTC
`created_at`. Use the new document ID in `GET /documents/{document_id}` to read
the same JSON, including the original whitespace. Repeated submissions create
separate documents. A missing client or document returns **404**.

**Why return the content on creation?** The assignment references the
`Document` schema for the 201 response. It lists `content` without marking it
as required. We return the full representation to match that schema and keep
POST and GET responses consistent. This repeats text the caller already has
and adds serialization and network costs. If we controlled the contract,
we could return only `id` and `created_at` with a `Location: /documents/{id}`
header and let callers fetch the full text on demand.

The limit is **1,000,000 UTF-8 bytes** of decoded content, excluding the title
and JSON syntax. Larger documents return **413** before inference. Blank fields
return **422**. An inference failure returns **500** with
`{"detail":"The document could not be indexed."}` and leaves no partial document.

## Local indexing

The first Docker build needs internet access to fetch the
[BGE-small-en-v1.5 model and tokenizer](https://huggingface.co/BAAI/bge-small-en-v1.5/tree/5c38ec7c405ec4b44b94cc5a9bb96e735b38267a)
(about 134 MB, MIT license). The Dockerfile pins the revision and verifies
both SHA-256 checksums. ONNX Runtime loads the model once per API process
at startup and runs on CPU. Document indexing works offline.

The encoder targets English. It processes up to 16 passages per batch, each
with up to 256 content tokens and a 32-token overlap to retain context at
boundaries. Each passage stores its text, a normalized 384-dimensional
embedding and a generated English `tsvector` with a GIN index. Keeping the
original text separately preserves exact reads and costs additional storage.

Inference runs outside the write transaction. PostgreSQL commits the original
and all passages together before the API returns 201. This makes the write
synchronous, so latency increases with token count. In one local Docker run
with a warm model and repeated English prose, 10 KB took 1.0 s, 100 KB took
5.4 s and 1 MB took 62.5 s (749 passages). These are single observations,
not service guarantees. For larger files, I would store the original bytes
in object storage and index asynchronously with a visible processing status.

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
