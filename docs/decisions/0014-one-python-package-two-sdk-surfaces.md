# ADR-0014: One Python package with agent and tool surfaces

- Status: Accepted
- Date: 2026-12-06
- Deciders: Team zeroShot
- Related: [overview §3, §7](../architecture/overview.md#3-containers-c4-level-2), [context-propagation](../architecture/context-propagation.md), [ADR-0002](0002-observe-and-verify-only-fail-open.md), [ADR-0004](0004-context-propagation-a2a-metadata-and-w3c-headers.md), [ADR-0006](0006-role-scoped-ingest-keys.md), [ADR-0012](0012-flat-monorepo-layout.md)

## Context and problem statement

The proposal describes "two small SDKs": an Agent SDK that wraps handoffs and records authority and claims, and a Tool SDK that independently reports what the tool received, decided and changed. They share context parsing, credential fingerprinting and event export. Should they be two packages or one?

## Decision drivers

- Shared core (context envelope, fingerprinting, exporter, config) must not be duplicated.
- Setup is "two lines of code" per component.
- Users should not install A2A or web-framework dependencies they do not use.
- A single place for the fail-open exporter ([ADR-0002](0002-observe-and-verify-only-fail-open.md)).
- Plain Python and the A2A SDK first; other frameworks later.

## Considered options

1. Two packages (an agent package and a tool package).
2. One package `chainsight` with two public surfaces, `chainsight.agent` and `chainsight.tool`, and optional extras for integrations.

## Decision outcome

Chosen option: "one package, two surfaces", because the shared core is large relative to each surface and versions cannot drift apart.

- Package: `chainsight`, in `sdk/python/`. Python 3.11 or newer; core dependency `httpx`.
- `chainsight.agent`: start runs, wrap handoffs, describe credentials, record exchanges and claims; `chainsight.tool`: read context, report received, decided and changed with evidence, publish the tool manifest.
- Shared core: context envelope, credential fingerprinting, bounded-queue exporter. Neither surface imports the other.
- Optional extras for integrations. Proposed names: `chainsight[a2a]` (the A2A adapter, with a pinned `a2a-sdk` range) and `chainsight[fastapi]` (a helper for tool servers). Others, such as LangGraph, are added later.
- The key role decides what a process may send ([ADR-0006](0006-role-scoped-ingest-keys.md)); the same package is installed in agents and tools.

## Consequences

- Good: one version, one release, one place to fix bugs in the exporter or fingerprinting.
- Good: extras keep optional dependencies out of core installs.
- Good: the demo installs a single package from the same commit ([ADR-0012](0012-flat-monorepo-layout.md)).
- Bad: a tool server installs agent code it does not use; the surfaces must stay import-independent so that this stays harmless.
- Bad: a breaking change in one surface bumps the version for both.
- Neutral: independence of evidence is enforced by keys on the server, not by package boundaries.

## Confirmation

- Import test: importing `chainsight.tool` does not import `chainsight.agent` or any extra, and vice versa.
- Install test in CI: the core wheel installs without `a2a-sdk` or `fastapi`; each extra installs and its adapter tests pass.
- Review check: the fingerprint and exporter code exists once, in the core.

## Pros and cons of the options

### Two packages

- Good: separate versioning and smallest install per role.
- Bad: duplicated or third shared package; versions can drift; more to publish.

### One package with extras

- Good: shared core, one release, simple setup.
- Bad: larger install for single-role users.

## More information

- Proposal §5 (two small SDKs) and §6 (plain Python + A2A SDK).
- [ADR-0004](0004-context-propagation-a2a-metadata-and-w3c-headers.md) for the A2A adapter and the version pin.
