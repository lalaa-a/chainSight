# ADR-0012: Flat monorepo layout

- Status: Accepted
- Date: 2026-12-06
- Deciders: Team zeroShot
- Related: [overview §8](../architecture/overview.md#8-repository-layout), [ADR-0007](0007-modular-monolith-fastapi.md), [ADR-0010](0010-nextjs-dashboard-with-bff.md), [ADR-0014](0014-one-python-package-two-sdk-surfaces.md)

## Context and problem statement

ChainSight has a dashboard (TypeScript), a server (Python), an SDK (Python), a demo and deployment files. The proposal names four workstreams: SDKs and context passing, ingest and findings, the dashboard, and demo testing and documentation. How should the code be organised in version control?

## Decision drivers

- Each workstream should own one obvious folder to limit merge conflicts.
- The demo needs the SDK and server at matching versions.
- A single GitHub repository is required by the submission process (`lalaa-a/chainSight`).
- Minimal tooling overhead for a student team.

## Considered options

1. Multiple repositories (one per component).
2. A monorepo with build-orchestration tooling (a workspace or task-runner framework).
3. A flat monorepo: `web/`, `server/`, `sdk/python/`, `demo/`, `deploy/`, `docs/`.

## Decision outcome

Chosen option: "flat monorepo", because it gives workstream ownership by folder and atomic cross-component changes without extra tooling.

- Layout: `web/` (Next.js), `server/` (FastAPI API and worker), `sdk/python/` (the `chainsight` package), `demo/` (three A2A agents, mock token service, mock orders tool, scenarios S1-S7), `deploy/` (Docker Compose, env examples) and `docs/` (including `docs/decisions/`).
- Each folder has its own dependency manifest and lockfile and can be built and tested alone.
- GitHub Actions uses path filters so a change under `web/` runs the web jobs, `server/` the server jobs, and so on. Changes to `docs/` skip code jobs. A change that spans folders runs each affected job.
- Shared contracts live in documents and generated artifacts ([ADR-0011](0011-contract-first-api-and-generated-types.md)), not in shared source folders.

## Consequences

- Good: one pull request can change an event schema, its server handler and its SDK together.
- Good: clear ownership; new contributors find things by folder name.
- Good: no orchestration tool to learn.
- Bad: CI path filters must be maintained; a missed filter can skip a needed job.
- Bad: root-level tooling does not span languages; each folder is installed separately.
- Neutral: a folder can be split into its own repository later if needed.

## Confirmation

- CI review: workflow files declare path filters per folder, and a docs-only change does not run the code jobs.
- Review check: new top-level folders require an update to [overview §8](../architecture/overview.md#8-repository-layout) or an ADR.
- The demo job installs `sdk/python` from the same commit, so version skew fails CI.

## Pros and cons of the options

### Multiple repositories

- Good: independent release cycles.
- Bad: cross-repo changes and version skew; harder for the team and graders to see one project.

### Monorepo with orchestration tooling

- Good: caching and dependency graphs.
- Bad: tool learning cost with little benefit at this size; the benefit at larger scale is not evaluated.

### Flat monorepo

- Good: simple; one folder per workstream.
- Bad: manual path filters.

## More information

- [overview §8 repository layout](../architecture/overview.md#8-repository-layout)
- Proposal §6 (four workstreams) and §8 (repository).
