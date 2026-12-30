# Contributing to ChainSight

> **Status:** Draft for Round 2 · **Owner:** WS4

Team zeroShot (UCSC), SparkX '26. Start with [docs/architecture/overview.md](docs/architecture/overview.md) and the [implementation plan](docs/plan/implementation-plan.md).

## Branching

| Rule | Detail |
|---|---|
| `main` | Protected; changes only through pull requests |
| Prefixes | `docs/`, `feat/`, `fix/`, `chore/`, `test/`, then a short kebab-case name, e.g. `feat/web-prototype` |
| Stacked branches | Allowed. Example: `docs/architecture` -> `docs/implementation-plan` -> `feat/web-prototype`. Open each PR against its parent, merge in order from the bottom, then rebase the children onto the new base before merging them |
| Size | Keep PRs reviewable; split unrelated changes |

## Commits

[Conventional Commits](https://www.conventionalcommits.org/): `type(scope): summary`, imperative, lowercase.

| Type | Use | Examples |
|---|---|---|
| `feat` | New behaviour | `feat(web): add run chain view` |
| `fix` | Bug fix | `fix(server): dedupe events on event_id` |
| `docs` | Documentation | `docs(adr): record 0016 local accounts` |
| `test` | Tests only | `test(scenarios): add S4 oracle` |
| `chore` | Tooling, CI, deps | `chore(ci): add web lint stage` |

Suggested scopes: `web`, `server`, `sdk`, `demo`, `deploy`, `adr`, `api`, `plan`, `ci`.

## Pull request checklist

- [ ] API change: `uv run python -m chainsight_server.contract` (in `server/`) and `npm run gen:api` (in `web/`) rerun and both outputs committed
- [ ] Tests added or updated; relevant tests and `npm run build` / `npm run lint` / `npm run test:e2e` pass
- [ ] Docs updated (including the status line and links)
- [ ] ADR added or superseded if the architecture changed
- [ ] Contract changes (ingest, query, `web/src/lib/api/types.ts`) reviewed by the owning workstream
- [ ] Oracle changes made in [findings-rules.md](docs/architecture/findings-rules.md) first
- [ ] Screenshots attached for UI changes
- [ ] No secrets, tokens or keys committed
- [ ] No real customer data; synthetic data only

## Review rules

| Rule | Detail |
|---|---|
| Approvals | At least 1 approval before merge |
| Contracts | The workstream that owns a contract reviews changes to it: WS1 context envelope and SDK surface; WS2 ingest schema, query API, rules, domain model; WS3 UI spec and dashboard; WS4 plan, CI, demo |
| Self-merge | The author merges after approval and green checks |
| Disagreement | Raise at the weekly contract review; record the outcome in an ADR if architectural |

## Architecture decision records

Significant or costly-to-reverse decisions get an ADR in `docs/decisions/` named `NNNN-short-title.md` (next number after 0016). Process and template: [docs/decisions/README.md](docs/decisions/README.md). Superseded ADRs are marked, not deleted.

## Documentation conventions

- GitHub Markdown; H1, then `> **Status:** ... · **Owner:** WSn`
- Sentence-case headings; tables over prose; no emojis
- Relative links; link to canonical documents rather than copying them ([domain-model.md](docs/architecture/domain-model.md) for names, [findings-rules.md](docs/architecture/findings-rules.md) for rules)
- Diagrams in Mermaid, no `#` or `;` in labels
- Dates in the plan are relative weeks labelled "planning estimate"

## Local setup

### Dashboard (`web/`)

Requires Node 20 or newer.

```bash
cd web
npm install
npm run dev     # http://localhost:3000, runs on typed fixtures of S1-S7
npm run build   # production build
npm run lint    # eslint
npm run test:e2e  # Playwright, mock mode, on its own production build at :3100 (first time: npx playwright install chromium)
npm run test:e2e:live  # against a running stack (compose or local): see web/playwright.live.config.ts
npm run gen:api   # after a server API change: regenerate src/lib/api/generated.ts from docs/api/openapi.json
```

Note: `web/AGENTS.md` says this Next.js version (16.x) has breaking changes; read `web/node_modules/next/dist/docs/` before changing framework-level code.

### Server and SDK

`server/` (FastAPI API and worker) uses Python 3.12 or newer, [uv](https://docs.astral.sh/uv/), `ruff` and `pytest`; setup and tests are in [server/README.md](server/README.md). `deploy/docker-compose.yml` runs the whole stack (Postgres, API, worker, dashboard; [deployment §2](docs/architecture/deployment.md#2-docker-compose)). CI (`.github/workflows/ci.yml`) runs lint and tests for the server, SDK and demo, and the web lint, types, build and e2e on every pull request. `sdk/python/` holds the `chainsight` package ([README](sdk/python/README.md)). `demo/` holds the scripted agents and the S1-S7 oracle test that runs everything together ([README](demo/README.md)): run it after any change to the SDK, ingest, the worker or the rules.

## Issue labels

| Label | Meaning |
|---|---|
| `ws1-sdk` | SDKs and context passing |
| `ws2-ingest` | Ingest and findings |
| `ws3-dashboard` | Dashboard |
| `ws4-demo-test-docs` | Demo, testing and documentation |
| `contract` | Touches an interface between workstreams |
| `adr` | Needs or changes an ADR |
| `bug`, `docs`, `research`, `risk` | Type labels (`risk` links to a register ID) |
| `blocked`, `good first task` | Status labels (Proposed) |
