# Deployment

> **Status:** Draft for Round 2 · **Owner:** WS4

How ChainSight runs locally, self-hosted, in CI and as a hosted demo. Container view: [overview §3](overview.md#3-containers-c4-level-2) and [diagrams §11](diagrams.md#11-deployment). Decisions: [ADR-0007](../decisions/0007-modular-monolith-fastapi.md), [ADR-0008](../decisions/0008-postgres-store-and-job-queue.md), [ADR-0012](../decisions/0012-flat-monorepo-layout.md). Built: Docker Compose with the `demo` profile (§2), its variables (§3), health checks (§5) and the CI jobs listed in §8. Everything else is **Proposed**.

## 1. Environments

| Environment | Purpose | How it runs | Data |
|---|---|---|---|
| Local dev | Daily work | `docker compose up` for Postgres; api, worker, web run from source with reload | Synthetic |
| Self-host | A team runs ChainSight for itself | `docker compose up` with the file in §2 and an `.env` | Operator's own |
| CI | Tests on every PR | GitHub Actions with a Postgres service container (§8) | Synthetic |
| Hosted demo | Round 3 demonstration | Candidate free tiers (§7) | Synthetic only |

## 2. Docker Compose

`deploy/docker-compose.yml` runs Postgres, the API, the worker and the dashboard:

```bash
cp deploy/.env.example deploy/.env   # set POSTGRES_PASSWORD and the admin account
docker compose -f deploy/docker-compose.yml up --build
```

Open <http://localhost:3000> and sign in with `CHAINSIGHT_ADMIN_EMAIL` / `CHAINSIGHT_ADMIN_PASSWORD`. That account is created on first start when the database has no users. Create a project, then its keys on the Setup page. SDKs send events to <http://localhost:8000>.

| Service | Image | Notes |
|---|---|---|
| `postgres` | `postgres:16-alpine` | Not published; volume `pgdata` |
| `api` | `server/Dockerfile` | Runs `alembic upgrade head`, then uvicorn on 8000 with `--no-proxy-headers` (the app reads `X-Forwarded-For` itself, §3). Healthy when `/readyz` is |
| `worker` | same image | `python -m chainsight_server.worker`; starts after the api is healthy, so migrations have run |
| `web` | `web/Dockerfile` | Next.js standalone server on 3000, built with `CHAINSIGHT_API_MODE=live`; calls the API at `http://api:8000` |

Choices:

- Ports bind to `127.0.0.1` unless `CHAINSIGHT_BIND` says otherwise. Put a TLS-terminating proxy in front for anything beyond localhost, and keep `CHAINSIGHT_COOKIE_SECURE=true` there.
- The network has a fixed subnet (`172.30.57.0/24`) so the dashboard has a fixed address (`.10`). `CHAINSIGHT_TRUSTED_PROXY_IPS` names only that address, not the subnet: traffic to the published API port arrives from the subnet's gateway, and trusting it would let any caller choose its throttling IP.
- The browser-facing dashboard origin (`CHAINSIGHT_DASHBOARD_ORIGIN`, default `http://localhost:3000`) becomes the API's `CHAINSIGHT_ALLOWED_ORIGINS`. Change it with `CHAINSIGHT_WEB_PORT`.
- The dashboard sets its own session cookie `Secure` whenever it runs as a production build, whatever `CHAINSIGHT_COOKIE_SECURE` says (that variable sets only the API's cookie, which the dashboard does not pass to browsers). Chrome and Firefox accept a `Secure` cookie on `http://localhost`; Safari may not (unverified), and no browser accepts it over plain HTTP to another host. Use HTTPS beyond localhost.
- `CHAINSIGHT_DASHBOARD_ORIGIN` is one exact origin: opening the dashboard at `http://127.0.0.1:3000` when it says `http://localhost:3000` makes every change fail as a cross-site request.
- Sign-in throttling: without an edge proxy (`CHAINSIGHT_TRUST_FORWARDED_FOR=false`, the default) every sign-in reaches the API from the dashboard's address, so the per-IP limit is one bucket for all users. Five wrong passwords from anyone then block every sign-in for 15 minutes; the per-email limit is unaffected. This is the v1 accepted risk in [backend-design §14](../backend/backend-design.md#14-authentication); an internet-facing instance should sit behind a proxy that appends the client address and set the flag.
- `POSTGRES_PASSWORD` is placed in a URL unescaped, so use URL-safe characters: `openssl rand -hex 24`.
- Base images use version tags, not digests. Pin digests for a release build.
- The mode is read at build time too (pages prerendered without a request), so the image is built for the mode it runs. A live-mode build needs no API URL.
- The `demo` profile adds the token service, the orders tool and the three agents, one container each from one image (`demo/Dockerfile`, build context: the repository root, because it installs the SDK from `sdk/python`). Nothing in it is published. Set `DEMO_AGENT_KEY` and `DEMO_TOOL_KEY` first, then `docker compose -f deploy/docker-compose.yml --profile demo up -d --build --wait`, and play scenarios with `... run --rm demo-run [S1 ...]`. Steps: [demo/README.md](../../demo/README.md#play-it).
- Not yet built: a bootstrap that creates the demo's project and keys by itself. For hand-built event streams without agents, `server/scripts/seed_dev.py` fills a local database with S1-S7.

## 3. Environment variables per service

The server reads `CHAINSIGHT_*` variables ([backend-design §15](../backend/backend-design.md)); this table lists what compose sets.

| Service | Variable | Required | Default in compose | Meaning |
|---|---|---|---|---|
| postgres | `POSTGRES_PASSWORD` | yes | none | Database password, also in the api's URL |
| api, worker | `CHAINSIGHT_DATABASE_URL` | yes | built from `POSTGRES_PASSWORD` | SQLAlchemy async URL |
| api, worker | `CHAINSIGHT_PUBLIC_INGEST_URL` | yes | `http://localhost:8000` | Ingest address shown on the Setup page |
| api, worker | `CHAINSIGHT_ALLOWED_ORIGINS` | yes | `CHAINSIGHT_DASHBOARD_ORIGIN` | Origins the dashboard API accepts changes from |
| api | `CHAINSIGHT_BOOTSTRAP_ADMIN_EMAIL`, `_PASSWORD` | first start | from `CHAINSIGHT_ADMIN_EMAIL`, `CHAINSIGHT_ADMIN_PASSWORD` | First user, created only when there are none; password 12+ characters |
| api | `CHAINSIGHT_COOKIE_SECURE` | no | `true` | `false` only for plain-HTTP localhost |
| api | `CHAINSIGHT_TRUSTED_PROXY_IPS` | no | the dashboard's address | Addresses or CIDR ranges whose `X-Forwarded-For` names the client |
| api | `CHAINSIGHT_DEFAULT_RETENTION_DAYS` | no | `14` | Default for new projects |
| web | `CHAINSIGHT_API_MODE` | no | `live` (image build arg) | `mock` serves the sample data |
| web | `CHAINSIGHT_API_URL` | live mode | `http://api:8000` | Server-side API base (BFF) |
| web | `CHAINSIGHT_TRUST_FORWARDED_FOR` | no | `false` | `true` only behind an edge proxy that appends the real client |
| compose | `CHAINSIGHT_BIND`, `CHAINSIGHT_WEB_PORT`, `CHAINSIGHT_API_PORT` | no | `127.0.0.1`, `3000`, `8000` | Published addresses |
| demo (profile) | `DEMO_AGENT_KEY`, `DEMO_TOOL_KEY` | to record | none | Become each service's `CHAINSIGHT_API_KEY`; without them the demo plays and records nothing |
| demo (profile) | `CHAINSIGHT_INGEST_URL`, `DEMO_*_URL` | no | the compose service names | Where events go, and where the demo's services find each other. SDK config ([sdk-design §8](../sdk/sdk-design.md#8-configuration)) |

## 4. Migrations

Alembic runs `alembic upgrade head` before the api accepts traffic (the `CMD` of `server/Dockerfile`). Rules (Proposed):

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
| Web | web | `GET /login` returns 200 (compose healthcheck) |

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

Checked on 31 Dec 2026 on the providers' own pages (prices in US dollars, before tax):

| Option | What the page says | Fit |
|---|---|---|
| One small virtual machine, running the existing Compose stack behind a TLS proxy | Price depends on the provider; not compared here | **Proposed.** The worker and database stay on, and it is the setup CI already tests. We look after updates and backups |
| [Railway Hobby](https://docs.railway.com/pricing/plans) | $5 a month, including $5 of usage; then $10 per GB of memory and $20 per vCPU a month | Works without managing a server. At $10 per GB, memory decides the cost: measure the stack first |
| [Fly.io](https://fly.io/pricing) | Free plan with $5 of usage a month once a card is added; smallest machine (256 MB) $2.19 a month; Basic managed Postgres $38, with a smaller Developer database payable from the $5 | Possible; the smallest machine may be too small for the API |
| [Render free](https://render.com/docs/free) | Web services stop after 15 minutes without traffic and take about a minute to start; the free database expires after 30 days | Not suitable free: the demo would stall, then lose its database |
| [Neon free](https://neon.com/docs/introduction/plans) (database only) | 100 compute hours a month, or 400 hours at the smallest size; sleeps after 5 idle minutes | Not suitable free: the worker polls every second (`worker_poll_interval_ms`), so the database never sleeps and the hours run out after about 16 days |

The dashboard can stay on Vercel, where the sample-data demo runs, or run in the same stack.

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

Built so far (`.github/workflows/ci.yml`): `server` (ruff, pytest with the scenario oracle on a Postgres 16 service), `sdk` (ruff, pytest on Python 3.11 to 3.13), `demo` (the `scenarios` row above: S1-S7 through real agents, SDKs, API and worker, with the canary scan), `web` (eslint, tsc, `next build`, Playwright on fixtures), `live` (Playwright against the compose stack) and `images` (builds the three Docker images, no push).

```mermaid
flowchart LR
    lint --> unit --> contract --> scenarios --> webbuild["web build"] --> e2e --> release
    unit --> bench
```

## 9. Secrets handling

| Secret | Where it lives | Rule |
|---|---|---|
| DB password, bootstrap admin password | `.env` (git-ignored) locally; host secret store in the hosted demo; GitHub Actions secrets in CI | Never committed; `.env.example` holds placeholders only |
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
