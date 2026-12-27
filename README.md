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

After the full seed, try these document searches.

| Query | Expected demo results |
| --- | --- |
| [utility bill](http://localhost:8001/search?q=utility%20bill&type=document) | June utility statement ranks first |
| [address proof](http://localhost:8001/search?q=address%20proof&type=document) | Includes June utility statement through semantic similarity |
| [income verification](http://localhost:8001/search?q=income%20verification&type=document) | Includes May payroll statement |
| [asset allocation](http://localhost:8001/search?q=asset%20allocation&type=document) | Portfolio review minutes ranks first |
| [chocolate cake](http://localhost:8001/search?q=chocolate%20cake&type=document) | Empty array |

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

Omitting `type` selects `all`. The response is a single array with up to 10
clients followed by up to 10 documents. Each group is ranked independently.
Every hit has a `type` field. Matching a client does not automatically return
their documents. Use `type=client` to skip document retrieval and inference.

## Search documents

Use [GET /search?q=address%20proof&type=document](http://localhost:8001/search?q=address%20proof&type=document)
to search document content. Each match includes `id`, `client_id`, `title`,
a `snippet` of up to 300 characters and a relative `url` for the original
document. Searches including documents require 1 to 256 BGE query tokens.
Longer queries return **422** to avoid silently dropping terms.

### When semantic search is unavailable

If the query encoder fails during a request, `type=document` and `type=all`
still return the usual JSON array with **200 OK** and this response header:

```http
Search-Degraded: semantic
```

Document results then come from keyword search alone. Client matches are
unaffected. Check the header even when the array is empty. For example,
`address proof` may miss a utility bill that uses different words. Clients
can warn users and offer a retry. The header is absent during normal searches
and for `type=client`. The API logs a warning when it falls back.

Invalid queries still return **422**. The fallback does not cover database
errors, model startup failures or document indexing.

### Document ranking

Two independent searches each return up to 30 distinct documents.

- **Keywords.** PostgreSQL matches all non-stop words within a passage using
  English `plainto_tsquery` and `@@`. The best `ts_rank_cd` score per document
  determines its rank. The excerpt comes from that passage.
- **Meaning.** The local encoder embeds the query as written. pgvector compares
  it with every passage. For cosine similarity `s` clamped at zero, the document
  score is `sum(s^3) / sum(s^2)`. Squared weights favor strong passages while
  allowing other passages to influence the score. Only documents scoring at
  least 0.50 qualify. The highest-scoring passage supplies the excerpt.

Reciprocal rank fusion adds `1 / (1 + rank)` for each list containing the
document, starting at rank 1. Ties use the document UUID. A document found
by both paths appears once with its keyword excerpt. Search runs locally
without a generative model.

The cutoff is provisional. On the demo data, an email address change outranks
the utility bill for `address proof`. Short acronyms such as `ESG` can also
produce unrelated matches. Evaluate these cases on more queries before
tuning the threshold. Exact vector search scans every passage. An optional
internal chunk limit can shortlist parent documents, then score all their
passages. This preserves each candidate's score but can miss relevant
documents. The limit is disabled by default. No HNSW index is required.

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
