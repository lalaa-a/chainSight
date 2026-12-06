# Deployment

> **Status:** Draft for Round 2 · **Owner:** WS4

How ChainSight runs locally, self-hosted, in CI and as a hosted demo. Container view: [overview §3](overview.md#3-containers-c4-level-2) and [diagrams §11](diagrams.md#11-deployment). Decisions: [ADR-0007](../decisions/0007-modular-monolith-fastapi.md), [ADR-0008](../decisions/0008-postgres-store-and-job-queue.md), [ADR-0012](../decisions/0012-flat-monorepo-layout.md). Nothing here exists yet; commands, module paths and variable names are **Proposed** until the server is built.

## 1. Environments

| Environment | Purpose | How it runs | Data |
|---|---|---|---|
| Local dev | Daily work | `docker compose up` for Postgres; api, worker, web run from source with reload | Synthetic |
| Self-host | A team runs ChainSight for itself | `docker compose up` with the file in §2 and an `.env` | Operator's own |
| CI | Tests on every PR | GitHub Actions with a Postgres service container (§8) | Synthetic |
| Hosted demo | Round 3 demonstration | Candidate free tiers (§7) | Synthetic only |

## 2. Docker Compose

Proposed `deploy/docker-compose.yml`. The `demo` profile adds the three agents, a mock token service and the mock orders tool. Use `docker compose --profile demo up`.

```yaml
name: chainsight

x-server-env: &server-env
  DATABASE_URL: postgresql+asyncpg://chainsight:${POSTGRES_PASSWORD:?set POSTGRES_PASSWORD}@postgres:5432/chainsight
  CHAINSIGHT_LOG_LEVEL: ${CHAINSIGHT_LOG_LEVEL:-info}

services:
  postgres:
    image: postgres:16
    restart: unless-stopped
    environment:
      POSTGRES_USER: chainsight
      POSTGRES_PASSWORD: ${POSTGRES_PASSWORD:?set POSTGRES_PASSWORD}
      POSTGRES_DB: chainsight
    volumes:
      - pgdata:/var/lib/postgresql/data
    healthcheck:
      test: ["CMD-SHELL", "pg_isready -U chainsight -d chainsight"]
      interval: 5s
      timeout: 3s
      retries: 10
    # not published to the host; reachable only on the compose network

  api:
    build: { context: ../server, dockerfile: Dockerfile }
    image: chainsight-server:dev
    restart: unless-stopped
    depends_on:
      postgres: { condition: service_healthy }
    environment:
      <<: *server-env
      CHAINSIGHT_SECRET_KEY: ${CHAINSIGHT_SECRET_KEY:?set CHAINSIGHT_SECRET_KEY}
      CHAINSIGHT_DEFAULT_RETENTION_DAYS: ${CHAINSIGHT_DEFAULT_RETENTION_DAYS:-30}
      CHAINSIGHT_COOKIE_SECURE: ${CHAINSIGHT_COOKIE_SECURE:-true}
      CHAINSIGHT_SEED_DEMO: ${CHAINSIGHT_SEED_DEMO:-false}
    # migrations run before the server starts; one replica only should run them
    command: >
      sh -c "alembic upgrade head &&
             uvicorn chainsight_server.main:app --host 0.0.0.0 --port 8000"
    ports:
      - "8000:8000"
    healthcheck:
      test: ["CMD", "python", "-c", "import urllib.request as u; u.urlopen('http://localhost:8000/readyz')"]
      interval: 10s
      timeout: 3s
      retries: 6

  worker:
    image: chainsight-server:dev
    restart: unless-stopped
    depends_on:
      api: { condition: service_healthy }   # api has applied migrations
    environment:
      <<: *server-env
      CHAINSIGHT_SECRET_KEY: ${CHAINSIGHT_SECRET_KEY:?set CHAINSIGHT_SECRET_KEY}
      CHAINSIGHT_WORKER_POLL_S: ${CHAINSIGHT_WORKER_POLL_S:-1}
    command: python -m chainsight_server.worker

  web:
    build: { context: ../web, dockerfile: Dockerfile }
    image: chainsight-web:dev
    restart: unless-stopped
    depends_on:
      api: { condition: service_healthy }
    environment:
      INTERNAL_API_URL: http://api:8000
      NEXT_PUBLIC_DATA_MODE: api           # "fixtures" for the prototype
      SESSION_COOKIE_SECURE: ${CHAINSIGHT_COOKIE_SECURE:-true}
    ports:
      - "3000:3000"

  # ---- demo profile: synthetic scenario S1-S7 ----
  token-service:
    profiles: [demo]
    build: { context: ../demo, dockerfile: Dockerfile }
    command: python -m demo.token_service        # mock RFC 8693 exchange, synthetic users
    environment:
      DEMO_SIGNING_SECRET: ${DEMO_SIGNING_SECRET:-demo-only-not-a-secret}

  orders-db:
    profiles: [demo]
    build: { context: ../demo, dockerfile: Dockerfile }
    command: python -m demo.orders_tool          # uses Tool SDK
    depends_on: { api: { condition: service_healthy } }
    environment:
      CHAINSIGHT_API_KEY: ${DEMO_TOOL_KEY:?run seed and set DEMO_TOOL_KEY}
      CHAINSIGHT_INGEST_URL: http://api:8000
      CHAINSIGHT_TOOL: orders-db

  orders-agent:
    profiles: [demo]
    build: { context: ../demo, dockerfile: Dockerfile }
    command: python -m demo.orders_agent
    depends_on: [orders-db, token-service]
    environment: &demo-agent-env
      CHAINSIGHT_API_KEY: ${DEMO_AGENT_KEY:?run seed and set DEMO_AGENT_KEY}
      CHAINSIGHT_INGEST_URL: http://api:8000
      TOKEN_SERVICE_URL: http://token-service:9000
      ORDERS_DB_URL: http://orders-db:9100
      CHAINSIGHT_AGENT: orders-agent

  billing-agent:
    profiles: [demo]
    build: { context: ../demo, dockerfile: Dockerfile }
    command: python -m demo.billing_agent
    depends_on: [orders-agent]
    environment:
      <<: *demo-agent-env
      CHAINSIGHT_AGENT: billing-agent
      ORDERS_AGENT_URL: http://orders-agent:9200

  support-agent:
    profiles: [demo]
    build: { context: ../demo, dockerfile: Dockerfile }
    command: python -m demo.support_agent
    depends_on: [billing-agent]
    environment:
      <<: *demo-agent-env
      CHAINSIGHT_AGENT: support-agent
      BILLING_AGENT_URL: http://billing-agent:9300

volumes:
  pgdata:
```

Notes:

- Keys cannot exist before a project does. Proposed bootstrap: with `CHAINSIGHT_SEED_DEMO=true` the api creates a demo project on first start and prints one agent key and one tool key once to its log; the operator copies them to `.env` as `DEMO_AGENT_KEY` and `DEMO_TOOL_KEY`. (Alternative: a CLI `python -m chainsight_server.seed`.) Never enable seeding on an internet-facing instance.
- Only the api and web ports are published. Postgres stays internal. Put a TLS-terminating reverse proxy in front for anything beyond localhost.
- Only a tool key is bound to `orders-db`; the demo agents share one agent key for simplicity (agent names come from `init`).

## 3. Environment variables per service

| Service | Variable | Required | Default | Meaning |
|---|---|---|---|---|
| postgres | `POSTGRES_USER`, `POSTGRES_PASSWORD`, `POSTGRES_DB` | yes | `chainsight` / none / `chainsight` | Database bootstrap |
| api | `DATABASE_URL` | yes | none | SQLAlchemy async URL |
| api | `CHAINSIGHT_SECRET_KEY` | yes | none | Signs sessions; 32+ random bytes |
| api | `CHAINSIGHT_DEFAULT_RETENTION_DAYS` | no | `30` | Default for new projects (hosted demo: 14) |
| api | `CHAINSIGHT_COOKIE_SECURE` | no | `true` | Set `false` only for plain-HTTP localhost |
| api | `CHAINSIGHT_ALLOWED_ORIGINS` | no | none | Only if browsers call the API directly (BFF normally avoids this) |
| api | `CHAINSIGHT_MAX_BATCH_EVENTS`, `CHAINSIGHT_MAX_BODY_BYTES` | no | `500`, `524288` | Ingest limits ([diagrams §4](diagrams.md#4-ingest-settlement-and-findings)) |
| api | `CHAINSIGHT_SEED_DEMO` | no | `false` | Demo bootstrap |
| worker | `DATABASE_URL`, `CHAINSIGHT_SECRET_KEY` | yes | none | As above |
| worker | `CHAINSIGHT_WORKER_POLL_S` | no | `1` | Job poll interval |
| worker | `CHAINSIGHT_SALT_ENCRYPTION_KEY` | no | none | Proposed, see [security-privacy §5](security-privacy.md#5-stride-threat-table) threat 6 |
| web | `INTERNAL_API_URL` | yes | none | Server-side API base (BFF) |
| web | `NEXT_PUBLIC_DATA_MODE` | no | `api` | `fixtures` or `api` (verify name against the prototype in `web/`) |
| web | `SESSION_COOKIE_SECURE` | no | `true` | Cookie flag |
| demo agents | `CHAINSIGHT_API_KEY`, `CHAINSIGHT_INGEST_URL`, `CHAINSIGHT_AGENT` | yes | none | SDK config ([sdk-design §8](../sdk/sdk-design.md#8-configuration)) |
| demo tool | `CHAINSIGHT_API_KEY`, `CHAINSIGHT_INGEST_URL`, `CHAINSIGHT_TOOL` | yes | none | Same, with a tool key |

## 4. Migrations

Alembic runs `alembic upgrade head` before the api accepts traffic (see compose `command`). Rules (Proposed):

| Rule | Reason |
|---|---|
| Exactly one process migrates; with several api replicas use a one-shot `migrate` job or a Postgres advisory lock | Avoid concurrent DDL |
| Migrations are forward-compatible with the previous app version for one release (add columns before using them) | Rolling deploys, rollback |
| Worker starts after the api is healthy | Schema is current |
| `raw_events` partitioning is introduced by a dedicated migration when needed (§9) | Controlled change |

## 5. Health and readiness

| Endpoint | Service | Meaning |
|---|---|---|
| `GET /healthz` | api | Process is up; no dependencies checked |
| `GET /readyz` | api | Database reachable and migrations at head |
| Worker | worker | Proposed: writes a heartbeat row; job lag (oldest due job age) exposed on the api's metrics and checked by `readyz` as a warning, not a failure |
| Web | web | `GET /` returns 200 (verify the route in the build) |

## 6. Backups (self-host)

| Item | Approach |
|---|---|
| Method | Scheduled `pg_dump -Fc` (cron or a sidecar container) to storage outside the Docker host; or volume snapshots |
| Frequency | Daily by default; since data is diagnostic and short-lived, losing a day is usually acceptable |
| Restore test | Quarterly restore into a scratch database |
| Privacy | Backups hold the same data as the database, including salts and key hashes: encrypt them and let them age out within the retention policy ([security-privacy §8](security-privacy.md#8-retention-and-deletion)) |

## 7. Hosted demo options (candidates to evaluate)

Nothing is chosen. **Verify current free-tier limits before Round 3; they change.**

| Component | Candidate type | Evaluate |
|---|---|---|
| api + worker | Container host with a free or low-cost tier (for example Fly.io, Render, Railway, Google Cloud Run) | Can it run a long-lived worker process? Cold starts? Memory and CPU limits? Outbound connections? |
| web | Node host (for example Vercel, Netlify, or the same container host) | Next.js 16 support, server-side rendering, environment variables |
| Postgres | Managed Postgres free tier (for example Neon, Supabase, Render) | Storage cap, connection limit, inactivity pause, backup availability, `SKIP LOCKED` support (standard Postgres) |

Risk: **free instances sleep** after inactivity. A sleeping api drops no data (SDKs queue and retry within limits) but the first request can take many seconds, which can break a live demo and make the SDK exporter back off. Mitigations: warm the services before the demo, run the demo suite against a local compose as fallback, keep a recorded walkthrough, and note that a sleeping worker delays settlement (runs stay `running`). Hosted demo retention: 14 days, synthetic data only.

## 8. CI/CD outline (GitHub Actions)

| Job | Runs | Notes |
|---|---|---|
| `lint` | ruff, mypy (server and SDK); eslint, tsc (web) | Fast, every push |
| `unit` | pytest for `sdk/` and `server/`; web unit tests | Postgres service container for server tests |
| `contract` | SDK events against the ingest schema ([ingest-api.md](../api/ingest-api.md)); role checks (agent key posting `tool.report` expects 403); generated TS types up to date | Fails on schema drift |
| `scenarios` | Replays S1–S7 through real SDKs, API and worker; asserts findings, verdicts and run statuses equal the [oracle](findings-rules.md#7-scenario-catalogue-and-test-oracle); includes the canary-secret scan | Postgres 16 service |
| `bench` | SDK overhead benchmark ([sdk-design §7](../sdk/sdk-design.md#7-performance-budget)) | Compared with a stored baseline |
| `web-build` | `next build` | Catches type and route errors |
| `e2e` | Playwright against compose (`--profile demo`) with seeded S1–S7 | Screenshots and traces as artifacts |
| `security` | `pip-audit`, `npm audit`, secret scan | Non-blocking at first |
| `release` (main only) | Build and push images; deploy to the hosted demo | Manual approval; verify host's deploy hook |

Pipeline order: lint → unit → contract → scenarios → web-build → e2e → release.

```mermaid
flowchart LR
    lint --> unit --> contract --> scenarios --> webbuild["web build"] --> e2e --> release
    unit --> bench
```

## 9. Secrets handling

| Secret | Where it lives | Rule |
|---|---|---|
| DB password, `CHAINSIGHT_SECRET_KEY` | `.env` (git-ignored) locally; host secret store in the hosted demo; GitHub Actions secrets in CI | Never committed; `.env.example` holds placeholders only |
| Ingest API keys | Environment variables of each agent and tool | Shown once; rotate by create, deploy, revoke ([security-privacy §6](security-privacy.md#6-api-key-management)) |
| Fingerprint salt | Database; never in env, logs or the dashboard | Optional encryption with `CHAINSIGHT_SALT_ENCRYPTION_KEY` (Proposed) |
| Demo secrets | Obviously fake values, flagged "demo only" | Never reused anywhere else |

## 10. Observability

| Signal | Approach |
|---|---|
| Logs | Structured JSON to stdout; request ID, status, rejection reason; no bodies, no `Authorization` |
| Metrics | Ingest counters (accepted, rejected by reason, deduplicated), SDK-reported dropped events, job lag, settle duration; Proposed `/metrics` in Prometheus format behind an internal port |
| Alerts (self-host, optional) | Job lag above a threshold; readiness failing; database connections near the limit |
| Tracing | None in v1; IDs are OTel-compatible for later |

## 11. Scaling path

| Step | Change | When |
|---|---|---|
| 1 | Vertical: larger Postgres, more connections | First sign of load |
| 2 | Stateless api replicas behind a load balancer; one migrator | Ingest CPU-bound |
| 3 | More worker replicas; `SKIP LOCKED` lets them share the job table | Job lag grows |
| 4 | Partition `raw_events` by month; retention drops partitions instead of deleting rows | Table size or purge cost |
| 5 | Read replica for dashboard queries; PgBouncer for connections | Query load |
| 6 | Revisit the broker decision ([ADR-0008](../decisions/0008-postgres-store-and-job-queue.md)) | Only if Postgres-as-queue becomes the bottleneck |

No throughput numbers are claimed; measure with a load test before sizing.
