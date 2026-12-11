# ChainSight server

> **Status:** In progress for Round 2 · **Owner:** WS2

The ingest, query and worker service ([backend design](../docs/backend/backend-design.md)). One FastAPI codebase, run as an API process and a worker process, on PostgreSQL 16.

## What is built

| Task | Part | State |
|---|---|---|
| WS2-01 | Settings, app factory, `/healthz`, `/readyz`, problem+json errors, `X-Request-ID`, Alembic with the full schema | Done |
| WS2-03 | Ingest keys: generation, SHA-256 lookup by prefix, role and bound tool, revocation, 10 s cache | Done |
| WS2-04 | `POST /v1/events`: per-event validation (`extra=forbid`), idempotent append, emitter stats, size caps, gzip, rate limits; `PUT /v1/tools/{tool}/manifest`; `GET /v1/sdk/config` | Done |
| WS2-05 | Projector: runs, hops, steps, claims, invocations, evidence, agents and tools, in the ingest transaction; provisional step verdicts (`verdicts.step_verdict`) | Done for the S1 refund run, including a shuffle, split and duplicate property test; S2–S7 are checked with the findings oracle (WS2-09) |
| WS2-07 | Job queue (`SKIP LOCKED` claim, backoff, dead letters, lease recovery), debounced settle job per run, settler, worker process (`python -m chainsight_server.worker`) | Done |
| WS2-08 | Verdict matrix and run-status rollup, used by the projector (provisional) and the settler (final) | Done |
| WS2-09 to 11 | Rules F1 to F5 (`findings`, pure), run graph loader, findings stored at settlement with counts, top finding and summary | Done: the S1 to S7 oracle on hand-built graphs, and S1 end to end through the API and worker |
| WS2-12 | Read API: `GET /api/v1/projects`, `/projects/{project}`, runs list (attention and newest sort, keyset cursor, status counts, filters), run, hop and step detail; response models named as in `types.ts` | Done; export, setup, keys and settings endpoints come with WS2-14 and 15 |
| Recompute | `recompute_ruleset` and `recompute_run`: settled runs are re-evaluated after a rules-relevant settings change, and at worker start when the deployed ruleset is newer | Done |
| WS2-16 | Cross-project isolation tests: every route under `/projects/{project}` (listed from the OpenAPI document, so new routes are covered) returns `404` for a non-member and changes nothing; two projects sharing one trace and step id never see each other's rows | Done |
| WS2-15 | Retention purge (`purge_retention`, daily per project, batched) and `GET …/runs/{trace_id}/export` (evidence bundle with SHA-256 over canonical JSON) | Done |
| WS2-14 | Admin API: `POST /api/v1/projects` (creator becomes owner), `GET`/`POST …/keys`, `POST …/keys/{key_id}/revoke`, `GET`/`PATCH …/settings`, `GET …/setup`; changes need the owner role and a same-origin request | Done |
| WS2-13 | Permissions aggregation: per-run usage (`findings/usage.py`), `aggregate_permissions` job queued by each settle for its day, `GET /projects/{project}/permissions?window=7d\|30d` | Done; window-level F2/F3 findings are open (no API reads project-level findings yet) |
| WS2-14 (part) | Dashboard sign-in: argon2id passwords, hashed session tokens, `POST /api/v1/auth/login`, `logout`, `GET /api/v1/auth/me`, CSRF origin check, login throttling, project membership check (`404` for non-members); `python -m chainsight_server.admin` | Done; project, key and settings endpoints come with the rest of WS2-14 |

Task list: [implementation plan §3.2](../docs/plan/implementation-plan.md#32-ws2---ingest-and-findings).

## Run the tests

Needs [uv](https://docs.astral.sh/uv/) and Docker.

```bash
docker run -d --name chainsight-pg-test -e POSTGRES_USER=chainsight -e POSTGRES_PASSWORD=chainsight \
  -e POSTGRES_DB=chainsight -p 127.0.0.1:55432:5432 postgres:16-alpine
cd server
uv sync
uv run pytest            # creates and drops its own database on that server
uv run ruff check && uv run ruff format --check
```

Point the tests at another server with `CHAINSIGHT_TEST_ADMIN_URL=postgresql://user:pass@host:5432/db`.

## Run the API

```bash
export CHAINSIGHT_DATABASE_URL=postgresql+asyncpg://chainsight:chainsight@127.0.0.1:55432/chainsight
export CHAINSIGHT_PUBLIC_INGEST_URL=http://localhost:8000
export CHAINSIGHT_ALLOWED_ORIGINS=http://localhost:3000
uv run alembic upgrade head          # migrations are a separate step, never run by the API
uv run uvicorn chainsight_server.main:app --reload
```

Configuration: [backend-design §15](../docs/backend/backend-design.md#15-configuration).

## Layout

| Path | Contents |
|---|---|
| `chainsight_server/main.py` | App factory and health endpoints |
| `chainsight_server/settings.py` | `CHAINSIGHT_*` environment variables |
| `chainsight_server/problems.py` | RFC 9457 error responses |
| `chainsight_server/db/` | Engine (UTC sessions), Alembic helpers, project creation |
| `chainsight_server/auth/keys.py` | Ingest keys |
| `chainsight_server/ingest/` | Event schemas (single source of the field rules), validation, batch service, manifests, rate limits |
| `chainsight_server/api/ingest/` | `/v1` routes |
| `migrations/` | Alembic revisions; the first one is the DDL from [database-schema.md](../docs/backend/database-schema.md) verbatim |
| `tests/` | pytest against a real PostgreSQL |

The code uses explicit SQL rather than ORM models ([database-schema §10](../docs/backend/database-schema.md#10-alembic-conventions)).
