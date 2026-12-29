# Wealth Search API

## Run locally

With Docker Compose installed, run from the repository root:

```sh
docker compose up --build
```

Compose starts PostgreSQL 18, runs Alembic to enable pgvector, then starts FastAPI.
The migration container should exit with code 0. No API key or environment file is required.

- [Swagger UI](http://localhost:8001/docs)
- [Document summary viewer](http://localhost:8001/demo) shows the source and the streamed response together.
- [GET /health](http://localhost:8001/health) returns `{"status":"ok"}`. This is a process liveness check.
- PostgreSQL is accessible only on the Compose network. Its credentials are for local development.

To change the host port, copy `.env.example` to `.env` and set `API_PORT`.
Run `docker compose down` to stop the services and keep the database volume.

## Hosted demo

Both environments run `wealth_api.main:app`. The default `APP_ENV=production`
requires HTTP Basic authentication. Local Compose explicitly sets `APP_ENV=local`
and binds the API to loopback. Any other value prevents startup.

1. Set `DATABASE_URL` to a private `postgresql+psycopg://` connection string.
   Run `alembic upgrade head` against that database before starting the API.
2. Set `BASIC_AUTH_USERNAME` and `BASIC_AUTH_PASSWORD` as runtime secrets.
   Use a unique, randomly generated password. The hosted app refuses to start
   if either value is missing or blank. The username cannot contain a colon.
3. Run the image with its default command behind HTTPS on port 8000.
4. In Northflank, open **Configure > More > Health checks** and add a
   **Readiness Probe** using TCP on port `8000`. The demo uses a 5-second
   initial delay, a 10-second interval, a 2-second timeout, a failure
   threshold of 3 and a success threshold of 1.
5. Wait for the probe to pass, then sign in at `/docs` or `/demo`.
   Verify that `/health` returns `{"status":"ok"}` and run a document search.

Uvicorn starts listening after the encoder loads. The TCP probe checks that
the port accepts connections without needing credentials for the protected
HTTP routes. It does not check PostgreSQL or the LLM provider.

The shared account grants access to every document and write operation.
Use fictional data only. For curl, pass the username and enter the password
at the prompt. Add `-N` to see summary events as they arrive.

```sh
curl -u "$BASIC_AUTH_USERNAME" "$BASE_URL/documents"
curl -u "$BASIC_AUTH_USERNAME" -N -X POST "$BASE_URL/documents/$DOCUMENT_ID/summary"
```

### Document upload limit

The hosted demo sets `MAX_DOCUMENT_BYTES=50000` at runtime. The default is
1,000,000 bytes. To reproduce the demo locally, set the same value in `.env`
and recreate the API container. Swagger shows the active limit on the upload
request and its 413 response. The limit only applies to new documents.

The demo runs synchronous indexing on 0.2 CPU and 512 MB. In an isolated
Docker test with those limits, indexing 1,000,000 bytes of synthetic English
text (762 passages) took 564 seconds. A concurrent document search waited
554 seconds for the shared encoder. The smaller demo limit reduces this wait.
Indexing time depends on the token count. For larger documents, run locally
with the default limit. A future version could store the upload first and
index it asynchronously with a status endpoint.

### Embedding resource limits

Set these runtime variables independently of `APP_ENV`. Leave them unset or
blank for the defaults. Invalid values (including zero) prevent encoder startup.

| Variable | Default | Hosted demo (0.2 CPU, 512 MB) |
| --- | --- | --- |
| `EMBEDDING_BATCH_SIZE` | 16 passages | 1 |
| `EMBEDDING_MAX_CONCURRENCY` | Unlimited | 1 |
| `ONNX_INTRA_OP_THREADS` | Automatic | 1 |
| `ONNX_INTER_OP_THREADS` | Automatic | 1 |

The API, seed and evaluation scripts use the same settings. Each API process
shares its encoder between document indexing and search. With one slot, a
query can wait for a whole document to finish encoding. Use one API process
on the hosted demo to avoid loading multiple copies of the model. Smaller
batches reduce peak inference memory. Tokenization still covers the full
document, so large uploads can exceed the demo's resources.

## Optional demo data

After the first build, run the seed from a second terminal. Normal
startup leaves the database unchanged apart from schema migrations.

```sh
# Add 12 fictional clients with email addresses and profile descriptions.
docker compose run --rm seed --clients-only

# Add the 12 clients and the original 24 documents for a small comparison.
docker compose run --rm seed --baseline

# Add any missing demo clients and documents up to the full set of 90.
docker compose run --rm seed
```

The default seed combines the [original 24 documents](scripts/data/clients.json)
with [66 evaluation documents](scripts/data/evaluation_documents.json).
The additional set contains 22 documents each for residence verification,
income verification and portfolio management. Domain labels are only for
evaluation. The search engine indexes the document content.

With the bundled tokenizer, 45 documents span one passage, 30 span two to four
and 15 span five to seven (197 passages in total). Use an empty database for
reproducible comparisons. All seed modes preserve existing data, so running
`--baseline` after the full seed will not shrink the corpus.

The loader uses the same validation and creation logic as the API.
It matches clients by first name, last name and email, ignoring case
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
| [utility bill](http://localhost:8001/search?q=utility%20bill&type=document) | Includes September water statement and June utility statement |
| [address proof](http://localhost:8001/search?q=address%20proof&type=document) | Includes Domestic meter history, but misses the utility bills in the top 10 |
| [income verification](http://localhost:8001/search?q=income%20verification&type=document) | Includes Employer payment register |
| [asset allocation](http://localhost:8001/search?q=asset%20allocation&type=document) | Portfolio review minutes ranks first |
| [chocolate cake](http://localhost:8001/search?q=chocolate%20cake&type=document) | Empty array |

### Relevance judgments

[relevance.json](scripts/data/relevance.json) records 30 English document
queries and the adviser intent used to judge them. Match by title, which is
unique in this fixed 90-document corpus. Grade the content alone. Client
profile matches and domain labels do not count.

- **2** gives direct evidence for the intent.
- **1** gives useful but incomplete or indirect evidence.
- **0** is irrelevant. Unlisted titles also score zero. Explicit zeros call
  out plausible false positives.

For example, a closing electricity bill for a landlord's vacant flat is
relevant to `utility bill` but does not establish the landlord's home address
for `address proof`. These are manual judgments for the demo, not formal
rules for accepting financial documents.

Use only the 20 calibration queries for tuning. Reserve the other 10 for
validation after choosing the settings. Both sets use the same documents.
The four calibration and two validation cases marked `expect_empty` measure
false positives separately. Exclude these cases from ranking metrics.

For the assignment's `address proof` example, also check whether any of
the residential bills listed in `expected_any` appears in the API's top 10.
Five other direct matches could otherwise give a perfect nDCG@5 while
missing every bill. The top 10 reflects the current API limit.

### Evaluate document search

Run the [evaluator](scripts/evaluate.py) independently of the API and demo seed.
It loads all 90 documents into a temporary schema in `test-db`, then rolls
back each split. The command leaves the API settings and development data
unchanged. See the [results and limitations](docs/search-evaluation.md).

```sh
docker compose run --rm --build evaluate
docker compose --profile test stop test-db
```

On Linux with native bind mount permissions, create `evaluation/` first
and run `docker compose run --rm --build --user "$(id -u):$(id -g)" evaluate`
so the container can write reports as your user.

Each run replaces three local files in the ignored `evaluation/` directory.

- `summary.json` compares the original hybrid baseline and the selected configuration.
- `results.csv` gives aggregate metrics by configuration and split.
- `query_results.csv` includes per-query metrics and the ranked titles.

The sweep compares lexical search, 75 semantic configurations and 525 hybrid
configurations. It varies the query prefix (none, `A document for `, or the
BGE retrieval instruction), pooling (weights proportional to similarity raised
to 0, 1, 2 or 4, or the maximum similarity), cosine cutoff (0.45 to 0.65 in
steps of 0.05) and RRF constant (0, 1, 2, 3, 5, 10, 60). Each path keeps up to
30 distinct documents before fusion. Stable fixture IDs break ties.

Select the hybrid configuration with the highest mean nDCG@5 on calibration
queries, using gain `2^grade - 1`. Break ties by lower false positive rate,
then higher recall@5 and higher MRR@10. On a complete tie, retain the current
RRF constant (1) when possible, then use grid order. Grades 1 and 2 both
count for recall and reciprocal rank. Only the original baseline and the
selected configuration run on validation queries.

### Replay query expansion offline

Run the [RRF experiment](docs/search-evaluation.md#tuning-reciprocal-rank-fusion-for-expanded-queries)
with the recorded Luna phrases. It uses the isolated test database and
requires no provider key. It makes no model API requests.

```sh
docker compose run --rm --build --entrypoint python evaluate -m scripts.evaluate_expansion
docker compose --profile test stop test-db
```

The command prints the local control, expanded baseline, selected candidate
and validation decision. It writes aggregate scores to
`evaluation/expansion_results.csv` and per-query rankings to
`evaluation/expansion_queries.csv`. These reports are separate from the
local retrieval sweep. The experiment leaves API settings unchanged.

### Replay ten Luna rounds

Use the [recorded sample](scripts/data/luna_samples.jsonl) to reproduce
the [robustness results](docs/search-evaluation.md#robustness-across-ten-luna-runs)
without an API key or new provider calls.

```sh
docker compose run --rm --build --entrypoint python evaluate -m scripts.evaluate_expansion --samples scripts/data/luna_samples.jsonl
docker compose --profile test stop test-db
```

The evaluator writes `robustness_results.csv` (means and sample standard
deviations), `robustness_rounds.csv`, `robustness_queries.csv` and
`robustness_usage.json` under `evaluation/`.

**Optional paid capture.** Only run the next command to collect a new
sample. With the API image built and the default Luna model and key
configured, it sends each of the 30 synthetic queries ten times. It refuses
to overwrite an existing `evaluation/luna_samples.jsonl`. Keep previous
captures under distinct names.

```sh
docker compose run --rm --no-deps -v ./scripts:/app/scripts:ro -v ./evaluation:/app/evaluation api python -m scripts.sample_luna --live
```

To evaluate a fresh capture, replace the replay command's sample path
with `evaluation/luna_samples.jsonl`. Each replay replaces the four reports.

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

### Search one client's documents

After seeding, [find John Doe](http://localhost:8001/search?q=john.doe%40neviswealth.com&type=client)
and copy his `id`. In [Swagger UI](http://localhost:8001/docs), set
`type=document`, paste that UUID into `client_id` and try `utility bill`.

```http
GET /search?q=utility%20bill&type=document&client_id=<client-uuid>
```

The results include *June utility statement* and exclude other clients'
bills, even when clients share an email. Both ranking paths filter by owner
before selecting candidates. The filter also applies during keyword-only
fallback. Omitting `client_id` searches across clients.

A valid UUID with no matching documents (including an unknown client) returns
**200 OK** with `[]`. A malformed UUID or a filter without an explicit
`type=document` returns **422**. This filter scopes search results only.
The API does not enforce access permissions.

### LLM-based Query Expansion with Reciprocal Rank Fusion

Document search runs locally by default, even with a configured API key.
To enable expansion for a request, set `expand=true` with `type=document`
or `type=all`. The service sends the text of `q` and the
[query expansion instructions](src/wealth_api/infrastructure/query_expansion.md) to
the provider. It never adds client IDs, search results or document bodies
to the prompt. The query itself may contain personal data. Use synthetic
queries for the demo. Client-only requests always stay local.

Set one provider key in the project root's ignored `.env` file. For OpenAI
the key alone selects the tested default. To change providers, set
`LLM_MODEL` as well. Choose a model that supports structured output.

| Provider | LLM_MODEL | Key variable | Verification |
| --- | --- | --- | --- |
| OpenAI Responses | `openai:gpt-6-luna` (default) | `OPENAI_API_KEY` | Live request and offline tests |
| Anthropic | `anthropic:<model-id>` | `ANTHROPIC_API_KEY` | Offline adapter tests |
| Google | `google:<model-id>` | `GOOGLE_API_KEY` | Offline adapter tests |

For GPT-6 Luna, expansion uses `reasoning_effort=none`. The prompt contains
no example queries or document names. After changing `.env`, run
`docker compose up -d --build`. Compare these requests after seeding.
The second can incur a provider charge.

```sh
curl -i 'http://localhost:8001/search?q=address%20proof&type=document'
curl -i 'http://localhost:8001/search?q=address%20proof&type=document&expand=true'
```

PydanticAI makes at most one model request with a six-second request timeout,
no retries and a 256-token output cap. The model can propose up to three
short phrases. Each distinct phrase goes through the same keyword and
semantic paths with the same optional `client_id`. The original query
keeps its RRF weight of 1. The alternatives split a second weight of 1
equally. All rankings merge by document ID before the final top 10.

The response body stays the same. For an explicit expansion request on
documents, inspect the `Search-Expansion` response header.

- `applied` means at least one alternative was searched. Results may vary.
- `unchanged` means the model proposed no distinct alternatives.
- `unavailable` means the original search ran alone, for example after a
  timeout, invalid model output or missing credentials.

The test suite uses simulated provider responses. See the
[prompt comparison and validation results](docs/search-evaluation.md#optional-query-expansion-with-gpt-6-luna).
The [offline replay](#replay-query-expansion-offline) uses fixed model outputs.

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
- **Meaning.** BGE prepends `Represent this sentence for searching relevant passages:`
  to the query before embedding it. The instruction is outside the user's
  256-token budget. Stored passages and keyword searches stay unchanged.
  pgvector compares the query with every passage. A document qualifies if
  its best passage has cosine similarity of at least 0.55. That passage
  determines the semantic rank and supplies the excerpt.

Reciprocal rank fusion adds `1 / (1 + rank)` for each list containing the
document, starting at rank 1. Ties use the document UUID. A document found
by both paths appears once with its keyword excerpt. The default search runs locally
without a generative model.

The [evaluation](docs/search-evaluation.md) explains the trade-off between
ranking and recall. With 90 documents, `address proof` ranks delivery
instructions ahead of residential evidence and misses the three target
bills in the top 10. On the original 24 documents, the new cutoff also
excludes the June bill for `address proof` and `proof of residence`. Two
strict expected failures track these cases in the integration suite.

Exact vector search scans every passage. An optional
internal chunk limit can shortlist parent documents before scoring. This
can miss relevant documents, so the limit stays disabled. No HNSW index
is required.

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

The [upload limit](#document-upload-limit) is **1,000,000 bytes by default**
and **50,000 bytes on the hosted demo**. It counts the UTF-8 bytes of the
decoded `content` string, excluding the title and JSON syntax. The exact
limit is accepted. Larger documents return **413** before inference or writes.
The demo returns `{"detail":"Content exceeds 50,000 UTF-8 bytes"}`.
Blank fields return **422**. An inference failure returns **500** with
`{"detail":"The document could not be indexed."}` and leaves no partial document.

## Try the summary viewer

Open [the viewer](http://localhost:8001/demo) from Swagger or directly.
With the [full demo data](#optional-demo-data), choose **Account opening
file review**, then select **Generate summary**. Try **Detailed summary**
to compare coverage. The switch is disabled for documents up to 150 words.

The viewer fills its selector from `GET /documents?offset=0&limit=100`.
The endpoint returns only IDs and titles, ordered by case-insensitive title
then ID. Offset starts at zero and limit accepts 1–100 (default 100).
Selecting a document loads its original text via `GET /documents/{id}`.
Browsing needs no model key. Only generating a summary sends the selected
text to the configured provider and can incur a charge.

The browser shows time from request to first non-blank text and to the
final `done` event, including network time. Only a completed summary can
be copied. Stopping or losing a stream discards the partial text. Stopping
cannot undo provider usage already incurred.

## Stream a document summary

`POST /documents/{document_id}/summary` generates a short English summary on
demand. It takes no request body. Use the document ID returned by an upload
or a document search. Set `OPENAI_API_KEY` in `.env` for GPT-6 Luna, or set
`LLM_MODEL` and the matching [provider key](#llm-based-query-expansion-with-reciprocal-rank-fusion).
Run `docker compose up -d --build` after changing configuration.

The API counts whitespace-separated words in the document body. It ignores
`detailed` for documents of 150 words or fewer. For longer documents,
`detailed=true` asks for more coverage of figures, conditions, exceptions
and pending actions.

| Document length | Mode | Requested length | Output token cap |
| --- | --- | ---: | ---: |
| Up to 150 words | Brief for either flag value | 30% | 512 |
| Over 150 words | Brief (default) | 20%, up to 120 words | 512 |
| Over 150 words | Detailed | 40%, up to 400 words | 1,024 |

The API rounds down to whole words, with a minimum of one. For example,
an 80-word document targets 24 words in both modes. A 688-word document
targets 120 words by default or 275 with `detailed=true`. Word counts are
prompt instructions, so output length may vary. The provider enforces
the token cap.

Each request can incur a charge. It sends the full stored text of **one**
document to the provider with the [summary instructions](src/wealth_api/infrastructure/summary.md).
The API adds no title, client profile, IDs or other documents. The text itself
may contain personal information. Use synthetic data for the demo. Summaries
are neither stored nor indexed. Both modes ask for facts stated in the
document. A reported total may appear in the summary, but the model should
never compute a new one or infer missing details. This is a prompt instruction.
The API streams the text without verifying each claim against the source.

```sh
curl -N -X POST -H 'Accept: text/event-stream' 'http://localhost:8001/documents/<document-uuid>/summary'
curl -N -X POST -H 'Accept: text/event-stream' 'http://localhost:8001/documents/<document-uuid>/summary?detailed=true'
```

The response uses Server-Sent Events (SSE). Each `delta` carries new text.
Parse the JSON in each `data` field, concatenate the `text` values in order
and preserve whitespace. A shortened example follows.

```text
event: delta
data: {"text": "The bill"}

event: delta
data: {"text": " totals GBP 81.60."}

event: done
data: {}

```

Invalid UUIDs return **422**, unknown documents **404** and missing provider
configuration **503** before streaming. Once the stream starts, HTTP **200**
alone does not guarantee success. Accept the summary only after `done`.
Discard partial text if the connection closes early or the stream ends with
an `error` event.

```text
event: error
data: {"detail": "Could not generate summary"}

```

The repository releases its database session before inference. PydanticAI
makes at most one provider request, with a 30-second run timeout and no
retries in either mode. A document within the upload limit can still
exceed the provider's context window. The API sends the full text without
truncation and reports provider failures through the stream.

### Evaluate document summaries

Run `uv run --locked python -m scripts.evaluate_summaries` to replay the
original 16 responses and 20 responses from the current prompt without an
API key or database. The [evaluation](docs/summary-evaluation.md) compares
fact coverage, unsupported claims, compression, stream latency and token
usage. Live capture is a separate paid opt-in.

## Local indexing

The first Docker build needs internet access to fetch the
[BGE-small-en-v1.5 model and tokenizer](https://huggingface.co/BAAI/bge-small-en-v1.5/tree/5c38ec7c405ec4b44b94cc5a9bb96e735b38267a)
(about 134 MB, MIT license). The Dockerfile pins the revision and verifies
both SHA-256 checksums. ONNX Runtime loads the model once per API process
at startup and runs on CPU. Document indexing works offline.

The encoder targets English. By default it processes up to 16 passages per batch, each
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

To test the viewer's event parser separately, run
`node --test tests/demo/stream.test.mjs` with Node.js 24.
Serving the viewer requires no Node.js installation or frontend build.

Run the full suite, including migrations and HTTP tests against an isolated
PostgreSQL database, with Docker Compose:

```sh
docker compose run --build --rm tests
docker compose --profile test stop test-db
```

The test database keeps its data in memory and discards it when stopped.
