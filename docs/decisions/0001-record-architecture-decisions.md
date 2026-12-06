# ADR-0001: Record architecture decisions

- Status: Accepted
- Date: 2026-12-06
- Deciders: Team zeroShot
- Related: [README](README.md), [architecture overview §9](../architecture/overview.md#9-decisions)

## Context and problem statement

ChainSight is built by four people across four workstreams (SDKs and context passing, ingest and findings, dashboard, demo and documentation) over several submission rounds. Decisions such as "agents cannot write tool records" or "no payloads are stored" shape every workstream. If the reasoning lives only in chat or in someone's head, it gets re-litigated, forgotten or silently reversed. How do we keep the reasoning behind significant decisions visible and stable?

## Decision drivers

- A small team where each member owns one workstream and must trust the others' contracts.
- Reviewers and later contributors need the "why", not only the "what".
- Low overhead: writing a record must take minutes, not hours.
- Decisions should be reviewable the same way code is.

## Considered options

1. No formal records; rely on chat and commit messages.
2. A wiki or shared document outside the repository.
3. Markdown Architectural Decision Records (MADR 4) in `docs/decisions/`, reviewed by pull request.

## Decision outcome

Chosen option: "MADR files in `docs/decisions/`", because they live next to the code, are reviewed in pull requests and have a known, light structure.

Rules:

- One file per decision, named `NNNN-short-title.md`, numbered sequentially from 0001 and never reused.
- Sections follow MADR 4: context, drivers, options, outcome, consequences, confirmation, pros and cons, more information. The template is in the [README](README.md#template).
- An accepted ADR is immutable. To change a decision, write a new ADR that supersedes it; the old one keeps its text, its status becomes Superseded and it links to the successor. Typos and broken links may be fixed.
- Statuses are Proposed, Accepted, Deprecated and Superseded.
- The index in the README is updated in the same pull request that accepts an ADR.

## Consequences

- Good: new teammates and reviewers can read the history of the design in order.
- Good: disagreements surface in a pull request before code is written.
- Bad: a small cost per decision; a team that skips writing records loses the benefit.
- Bad: immutability means a changed mind costs a new file, which is deliberate friction.
- Neutral: the architecture documents state the current design; ADRs state how we got there.

## Confirmation

- Pull-request review: a change that alters a decision listed in the index must include a new or superseding ADR, or the reviewer asks for one.
- The README index is checked by hand in review: every file in this folder has a row and every row links to an existing file.
- Architecture documents link to the ADR for each decision (see the table in the overview).

## Pros and cons of the options

### No formal records

- Good: zero effort.
- Bad: reasoning is lost; decisions get revisited.

### Wiki or external document

- Good: easy to edit.
- Bad: drifts from the code, has no review flow and may not be visible to graders or contributors.

### MADR in the repository

- Good: versioned with the code, reviewed by pull request, linkable from other docs.
- Bad: requires discipline to keep the index current.

## More information

- MADR: https://adr.github.io/madr/
- Index and template: [README](README.md)
- Decision table: [overview §9](../architecture/overview.md#9-decisions)
