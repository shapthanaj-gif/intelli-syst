# Axio Universal Deep Research System — six-phase integrated implementation

Updated from the supplied `phase3-content-acquisition.zip`. JSON request → live source discovery → adaptive acquisition → relational knowledge → bounded verification → validated JSON report. Native Windows development and native Linux production configuration are provided. Docker and paid cloud services are not required.

**Revision 2 — recovery and isolation:** an integrated development implementation of the six phases with 21 passing automated fixture/unit/API tests. This revision adds durable phase checkpoints, bounded worker recovery, durable estimated model token reservations, idempotent initial and regenerated report persistence, opt-in public HTTP caching, tenant-scoped embedding reuse, and a native Unix-socket browser renderer/broker architecture. The SQLite migration smoke test passed. Production PostgreSQL/pgvector, Valkey/Celery, Nginx, actual isolated Chromium rendering and live online research are still unvalidated in this sandbox. Read `docs/IMPLEMENTATION_STATUS.md`, `docs/REVISION_2.md` and `docs/TEST_RESULTS.txt`.

## Windows quick start (no Docker)

Extract the ZIP into a new folder. Do not copy the old `.venv` or legacy Phase 3 `data/research.db` into it. If upgrading revision 1, stop all services and back up the existing `data/knowledge.db` and originals directory before copying them to the new project. `init-db` adds the new checkpoint/usage tables in local development; native PostgreSQL operators must run Alembic migrations. Do not run multiple local API processes against SQLite. Install Python 3.10+ and Ollama if they are not already installed. In PowerShell from the extracted project root:

```powershell
py -3.10 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m playwright install chromium
ollama pull qwen3:4b
ollama pull nomic-embed-text
ollama list
.\.venv\Scripts\python.exe -m app.cli init-db
.\.venv\Scripts\python.exe -m uvicorn app.api:app --host 127.0.0.1 --port 8000 --no-proxy-headers
```

If Ollama is not running, start it using `ollama serve` in a separate terminal, then retry. If an existing Ollama background service is active, do not launch a second one. If `py -3.10` is unavailable, use the actual installed Python 3.10–3.12 executable to create the environment. The optional scripts `scripts/setup-windows.ps1` and `scripts/start-windows.ps1` automate setup and startup. Activation is unnecessary when calling the venv executable directly. Installing packages, browsers and model weights requires network access on your computer.

Open http://127.0.0.1:8000/docs. Select POST `/research`, Try it out, and submit JSON:

```json
{"topic":"Residential Real Estate Market in Australia"}
```

The API returns HTTP 202 with a generated `research_id` and `status: queued`. Copy the ID exactly, without a leading space. Poll GET `/research/{research_id}` (once every 5–10 seconds; rapid polling hits rate limits). When terminal, retrieve GET `/research/{research_id}/results`. On completed research, it returns the stored complete report JSON. On blocked/failed/cancelled or partial research without permitted report generation, it returns an explicit status object and `report: null`. A partial report can be requested through `reporting_permissions.allow_partial_report: true`; `examples/input.json` enables this to make incomplete evidence visible rather than fabricate a complete result.

For a smaller initial real research run use `examples/input.json`, or run the CLI without opening the API:

```powershell
.\.venv\Scripts\python.exe -m app.cli research --input examples/input.json --output examples/live_report.json
```

This performs actual search/model calls when services are available. Exit code 0 denotes a completed report; 2 denotes partial/blocked/failed output. There is no automatic switch to fabricated sources. DDGS, Crossref, OpenAlex and Australian open-data catalogue adapters are provided; SearXNG is optional. Provider access, terms and quotas must be verified. No paid API is required by design; free services are not guaranteed to work for every query or commercially. Configure `SEARXNG_URL` or an optional `OPENALEX_API_KEY` if available. `OLLAMA_MODEL`, `OLLAMA_EMBED_MODEL`, and `OLLAMA_BASE_URL` are configurable environment variables. The schema uses 768-dimensional embeddings for the initial nomic model. Larger models may be needed for high-quality verification and comprehensive research. The local default research wall-clock budget is 900 seconds; slow hardware may need a carefully adjusted server-side budget in `app/config/settings.py`. Do not increase uncontrolled parallelism.

## Six stages

| Phase | Source module | Main output |
|---|---|---|
| 01 | `app/phase1_planning.py` | LLM/Pydantic research plan, requirements, linked query batch |
| 02 | `app/phase2_search.py` | Real-provider results, raw/normalized persistence, source deduplication and ranking |
| 03 | Existing `app/phase3.py`, `processors.py`, `content.py`, `fetcher.py`, `browser.py` | HTTP-first/Chromium fallback, BeautifulSoup/lxml, Trafilatura fallback, documents, hashes, versions and chunks |
| 04 | `app/phase4_knowledge.py`, `app/database/` | Relational persistence, embeddings, research-scoped retrieval; PostgreSQL FTS/vector branch and SQLite fallback |
| 05 | `app/phase5_verification.py` | Requirement/quality assessments, exact evidence passages, conflicts, gaps, follow-up queries |
| 06 | `app/phase6_reporting.py` | Dynamic evidence-backed chapters, citations, model support validation, versioned JSON reports |

`app/research_service.py` orchestrates the stages and revisits Phases 2–5 if needed. All core logic remains server-side. The initial report is generated automatically; POST `/research/{id}/report` with a JSON report instruction requests another version using stored evidence. Poll `/research/{id}/report/status` and retrieve `/reports/{report_id}`. The legacy Phase 3-only diagnostic scripts (including the Wikipedia stand-in) have been retained in `legacy_scripts/` solely for historical comparison. They are not used by the current API. The current results contract is a Phase 6 report rather than the original Phase 3 debug bundle; use paginated `/research/{id}/documents` and `/research/{id}/chunks` to inspect intermediate content without duplicating full text.

JSON schemas are in `examples/input_schema.json` and `examples/output_schema.json`. Report structure follows Phase 6 section 17, with metadata and claim fields additionally included from section 12.2. The original Phase 1 JSON did not contain the Phase 2 query batch; the planner adds `search_queries` linked to the reference subtopics and information requirements.

## Security and environment boundaries

Development uses a single API process, loopback-only access, local SQLite (`data/knowledge.db`), bounded tasks and a local rate limiter. Optional JWT authentication is available; never expose this development server publicly. Production config rejects SQLite, missing Valkey/broker, missing GeoIP database, disabled security and placeholder JWT secrets. The native Nginx template restricts region (AU by default) or explicit approved developer IPs. Both gateway and app rate-limit; developer exceptions never bypass auth or quotas. Approved IPs are deployment configuration, not hardcoded.

Read `deploy/README.md` for native Linux deployment, `deploy/systemd/`, `deploy/nginx.conf.example`, `deploy/axio.env.example` and Alembic. Production infrastructure is not validated here; operator must configure real services, private networking, licenses, certificates, user authentication, backups and validate the included network-isolated browser service. The production worker never launches in-process Chromium. No Docker or cloud infrastructure is needed.

## Tests

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements-test.txt
.\.venv\Scripts\python.exe -m pytest -q
```

Automated tests use deterministic fixture providers/model/acquisition and a fresh temporary SQLite DB. They check all six stage integration, follow-up iteration, report JSON, citations and versioning, rejection of unsupported claims, partial/blocked outcomes, HTML/reference/formula cleaning, CSV/XML/XLSX, chunk size/version, URL normalization, SSRF basics, region/allowlist/rate limit logic, tenant isolation and fail-closed production config. They do not establish model quality or live acquisition reliability. `benchmarks/` contains crawler and read-only gateway load-test harnesses; results must be measured on your actual environment.

## Revision 2 recovery and knowledge reuse

- Phase boundaries are recorded in `research_checkpoints`. Completed search and acquisition work is reused on restart; an interrupted phase may replay. SQLite development resumes checkpointed jobs on startup; production dispatcher recovery uses PostgreSQL advisory locks with at most two requeues for stale running jobs. Existing revision-1 interrupted jobs without checkpoints are not automatically replayed.
- The report commit is reused when a worker is interrupted after saving the initial report. Regeneration requests commit their completed marker atomically with the report version. Model generation reserves estimated token costs persistently in `research_usage` for each job/request. The 900-second execution timeout remains per attempt, not an all-attempt wall-clock deadline.
- Optional `AXIO_PUBLIC_CACHE_HOSTS` is a JSON list of exact rights-approved hostnames. By default it is empty. Only anonymous HTTPS GETs without query strings, redirects, cookies or private/no-cache headers, with explicit public freshness directives, are eligible for small bounded shared HTTP caching. Retrieval timestamps are preserved and crawl compliance checked again on cache hits. Cached content is not verified evidence. Identical chunk embeddings can be reused within the same tenant; other tenants' embeddings are not accessed.
- The optional production renderer uses two Unix sockets and a separate Linux network namespace. Chromium cannot use direct network egress in the proposed systemd configuration. Its resource broker performs pinned, policy-checked GETs only. The native boundary must be validated on the actual host; leave `AXIO_RENDER_SOCKET` unset until then. See `deploy/README.md`.

## Current limitations

Live provider and model quality, production database/vector retrieval, distributed cache and broker behavior, real Linux namespace and browser isolation, gateway/TLS and 1,000+ concurrent-user capacity require actual staging tests. Phase replay may repeat provider calls or retain additional interrupted verification records. Per-section report checkpoints, cumulative wall-clock budgets, public document-license governance, conditional ETag revalidation, scheduled monitoring, separately scalable non-browser phase queues, full requirements reconciliation and independent research-quality benchmarks remain incomplete. No genuine market research report or fabricated benchmark is shipped. The native deployment templates are not certification of production readiness.
