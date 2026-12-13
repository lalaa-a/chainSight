# ChainSight dashboard UI specification

> **Status:** Draft for Round 2 · **Owner:** WS3

The screens a developer uses to answer "who allowed it, through which agent, and did it really happen?". This document is the design target for the Round 2 prototype in `web/`. Vocabulary (enums, finding codes, F1-F5, S1-S7) is canonical in [domain-model.md](../architecture/domain-model.md) and [findings-rules.md](../architecture/findings-rules.md); response shapes are canonical in `web/src/lib/api/types.ts` (generated from OpenAPI in Round 3, [ADR-0011](../decisions/0011-contract-first-api-and-generated-types.md)). Data access is described in [ui-backend-integration.md](ui-backend-integration.md). Architecture: [ADR-0010](../decisions/0010-nextjs-dashboard-with-bff.md). Sign-in: [ADR-0016](../decisions/0016-dashboard-auth-local-accounts.md).

Items marked **Proposed** are choices this document makes where the canonical docs are silent; they are collected in [Proposed decisions](#proposed-decisions).

## 1. Principles

| # | Principle | Consequence in the UI |
|---|---|---|
| 1 | Claim vs evidence is visible at a glance | Agent claims are drawn **hollow/outlined**; tool-verified facts are drawn **solid**. The verification drawer places a hollow card next to a solid card. |
| 2 | Plain-language findings first, raw facts one click away | Run page opens on a one-sentence summary and finding cards; hops, steps, event ids and fingerprints sit in drawers or collapsed sections. |
| 3 | Narrowing scopes is normal | A removed scope is neutral. It is red only when a later step needed it (F1). Domain-model section 6. |
| 4 | Never colour alone | Every status is colour + icon + text label. |
| 5 | Mark sample data once | One badge, "Prototype synthetic data", in the top bar, shown only in mock mode. Not repeated per screen. |

Core rule carried from the domain model: an agent saying "completed" never counts as verified. "Verified denied" is a normal, successful verification.

## 2. Information architecture and route map

| Route | Screen | Prototype |
|---|---|---|
| `/` | Projects | Yes |
| `/p/[project]/runs` | Runs list | Yes |
| `/p/[project]/runs/[traceId]` | Run chain | Yes |
| `/p/[project]/runs/[traceId]?hop=<hop_id>` | Run chain + hop drawer (deep link) | Yes |
| `/p/[project]/runs/[traceId]?step=<step_id>` | Run chain + verification drawer (deep link) | Yes |
| `/p/[project]/agents` | Permissions report | Yes |
| `/p/[project]/setup` | Setup flow | Yes |
| `/p/[project]/settings` | Keys and settings | Yes |
| `/login` | Sign in (local accounts, ADR-0016) | Documented only |

`?hop` and `?step` are mutually exclusive; if both are present, `step` wins (**Proposed**). The demo project is "Acme Support (demo)", slug `acme-support`.

```mermaid
flowchart LR
    Login["/login<br/>(Round 3)"] --> Projects["/ Projects"]
    Projects --> Runs["Runs list"]
    Runs -->|row| Run["Run chain"]
    Run -->|connector| Hop["Hop drawer<br/>?hop="]
    Run -->|steps row| Ver["Verification drawer<br/>?step="]
    Run -->|finding: View hop/step details| Hop
    Run -->|finding: View hop/step details| Ver
    Hop -->|downstream step| Ver
    Run -->|Export evidence| Export[("EvidenceBundle JSON")]
    Run -.->|agent name| Perm["Permissions report"]
    Runs --> Perm
    Perm -->|linked finding| Run
    Projects --> Setup["Setup"]
    Setup -->|verify OK| Runs
    Runs --> Settings["Settings"]
    TopSearch["Top bar: trace-ID search"] --> Run
```

The user journey (proposal section 7): Runs list -> Run chain -> Hop detail -> Verification -> Permissions report and evidence export. Setup is the first-run path.

## 3. App shell

```
+--------------+---------------------------------------------------------------------------+
| (logo)       | Acme Support (demo) / Runs / 11345463           [Go to trace id] [Proto] |
| ChainSight   +---------------------------------------------------------------------------+
| Acme Support |                                                                           |
| acme-support |                          page content                                     |
| > Runs     n |                                                                           |
|   Permissions|                                                                           |
|   Setup      |                                                                           |
|   Settings   |                                                                           |
+--------------+---------------------------------------------------------------------------+
```

| Part | Behaviour |
|---|---|
| Sidebar | Logo; project name and slug (the name links to the projects page; a switcher dropdown is **Proposed** for Round 3); nav Runs (with a count of runs needing attention: failed + unverified + flagged), Permissions (`/agents`), Setup, Settings. Active item has `aria-current="page"`. Below 1024 px it becomes a strip above the page with a horizontally scrolling nav. |
| Top bar | Breadcrumb (project / section / first 8 characters of the trace id), a `nav` labelled "Breadcrumb"; trace-ID search ("Go to trace id": 32 hex characters open `/p/[project]/runs/[traceId]`; 4 to 31 hex characters open the runs list with `?q=`; anything else shows the inline error "Enter a trace id: 32 hex characters, or at least 4 to search.", linked with `aria-describedby`; an unknown full id lands on the run not-found page); badge "Prototype synthetic data" (the only sample-data marker, shown in mock mode only). `/` hides the project nav and shows only the logo and badge. |
| Skip link | "Skip to content" is the first focusable element. |
| Theme | Light, Dark or System, from a labelled toggle in the header on every screen (top-right). System, the default, follows `prefers-color-scheme`. The choice is kept in `localStorage` and applied before the first paint; the dark theme mirrors the light palette (section 6). |

## 4. Screens

Every screen below lists states in one table. All screens share these:

- **Loading:** skeletons shaped like the final layout, `aria-busy="true"`; no spinner-only states.
- **Error (5xx / network):** inline banner "Couldn't load this page" + Retry; page chrome stays. Mapping in [ui-backend-integration.md](ui-backend-integration.md#error-mapping).
- **401** redirects to `/login` (Round 3). **403** shows "You don't have access to this project". **404** shows "Not found" with a link back to the list.

### 4.1 Projects (`/`)

**Question answered:** which workspace am I looking at?

```
+----------------------------------------------------------------------------------------+
| Projects                                                           [Prototype · synth] |
|                                                                                        |
| +-----------------------------------+                                                  |
| | Acme Support (demo)               |  acme-support                                    |
| | 12 runs in 7 days                 |                                                  |
| | [x 1 Failed] [! 2 Unverified] [~ 3 Flagged] [. 1 Running] [v 5 Verified]             |
| +-----------------------------------+                                                  |
+----------------------------------------------------------------------------------------+
```

| Aspect | Spec |
|---|---|
| Components | EmptyState, StatusBadge (compact counts) |
| Data | `listProjects()` -> `ProjectSummary[]` (`slug`, `name`, `runs_7d`, `status_counts`) |
| Interaction | Card is one link to `/p/[slug]/runs`. Enter/Space activates. |

| State | Rendering |
|---|---|
| Loading | Two card skeletons |
| Empty | "No projects yet" + explanation that projects are created in the dashboard; (Round 3: Create project) |
| No results | n/a |
| Error | Shared |
| Running | A sky-blue pulsing dot beside the Running count when `status_counts.running > 0` |
| Provisional / gap / orphan / broken | n/a |

**Acceptance:** the demo card shows counts that equal the fixture runs; the card is reachable and activatable by keyboard.

### 4.2 Runs list (`/p/[project]/runs`)

**Question answered:** which run needs my attention first? (Journey step 1.)

```
+----------------------------------------------------------------------------------------------+
| Runs                                                                                         |
| Open a run to see where authority changed and what the tool actually recorded.               |
|                                                                                              |
| [All 12] [Failed 1] [Unverified 2] [Flagged 3] [Running 1] [Verified 5]                      |
| [ Search label or trace id ]  Finding [Any v]  Order [Needs attention first v]  Clear filters|
| 13 runs                                                                                     |
|                                                                                              |
| (.) Running  Refund order 91  7c1a2e09  (o)-(o)-(o)-[]  started 09:20:05 UTC   3 steps so far |
|                                                                                              |
| Status      Run                        Chain                Steps         Findings      Started  Took |
| ----------------------------------------------------------------------------------------------|
| [x] Failed  Refund order 42            (o)-(o)-//-(o)-[]    [##..] 1 of 2  [HIGH] orders:write 6 Dec,  4.2 s |
|             11345463 for demo-operator authority lost       verified       was removed... 09:12        |
| [~] Flagged Refund order 61            (o)-(o)===(o)-[]     [####] 2 of 2  [MED] ...      6 Dec,  3.1 s |
|             ...                        credential forwarded verified                    09:40        |
+----------------------------------------------------------------------------------------------+
```

| Component | Detail |
|---|---|
| Tabs | All, Failed, Unverified, Flagged, Running, Verified; counts from `RunsPage.counts`. Selecting sets `status`. Tabs are a `tablist`. |
| Search | `q` (trace id prefix or label text); debounced 250 ms; syncs to URL `?q=`. A filter or tab change made while a search is pending takes the typed text with it. The box follows the URL when something else changes it (the top-bar trace search, the Runs nav link). |
| Finding-type filter | Select over `FindingCode` (8 values, labelled by plain title, e.g. "Authority lost"); sets `finding`. |
| Order | Select over `sort`: "Needs attention first" (`attention`, default, omitted from the URL) or "Newest first" (`newest`). |
| Result count | Fixed-height row immediately below the filters; announces updates via `aria-live="polite"`. |
| Clear filters | Always occupies space; disabled when none of `status`, `finding` or `q` is set. Clears those three (not the order). |
| Live strip | One compact row per running run, from a second `listRuns` call with `status=running` (skipped when the Running tab is selected): pulsing sky dot, "Running", label, short trace id, mini chain, "started 09:20:05 UTC", "n steps so far". Hidden when none. Pinned above the table, as domain-model section 5. No ticking timer: times are absolute, so the server and the client render the same text. |
| Table | Columns: **Status** (StatusBadge) · **Run** (label, else `entry_operation`; short trace id as `trace_id.slice(0,8)`; "for <alias>" from `principal.alias`, else `principal.ref`) · **Chain** (MiniChain, below) · **Steps** (StepBar + "1 of 2 verified") · **Findings** (SeverityBadge of `top_finding`, its full title, "and n more"; "None", or "After it settles" while running) · **Started (UTC)** (day and time, "6 Dec, 09:12"; the full ISO time in the tooltip) · **Took** (`duration_ms`, or "running" with a live dot) · a chevron affordance; the whole row opens the run. The header stays sticky while the rows scroll. |
| Row | The whole row is a link to `/p/[project]/runs/[trace_id]` (a stretched link from the Run cell, so the row has one tab stop). |
| Sort | Default `sort=attention` (domain-model section 5 order); any column header can sort the loaded rows locally (with `aria-sort`). Up to 200 runs load per filter; the table shows 20 at a time with Previous/Next controls. |
| Filtering | Done by the server: the page reads `searchParams` and calls `listRuns` with them, as the live API will. The table dims while the next result loads. |
| Pagination | "Load more" appends `next_cursor` page (Round 3; prototype serves one page). |

MiniChain: agents from `RunSummary.chain` as hollow rings (they claim), tools from `tools` as solid squares (they record). `RunSummary.flagged_hop` (query-api section 4) marks one hop: a red cut for `authority_lost`, a violet segment for `credential_forwarded`, a dashed gap for `chain_broken`, each followed by the reason in words ("authority lost"). The SVG has a text alternative that names the agents, the tool and the flagged hop.

**Data:** `listRuns(project, RunsQuery)` -> `RunsPage` (`RunSummary[]`, `counts`, `next_cursor`).

| State | Rendering |
|---|---|
| Loading | Header, tabs and 6 skeleton rows |
| Empty (no runs ever) | EmptyState "No runs yet" + button "Set up instrumentation" -> `/setup` |
| No results | EmptyState "No runs match these filters" + "Clear filters" |
| Error | Shared banner above table |
| Running | Live strip; row status "Running" with pulsing dot; Steps shows a hatched bar and "n of m so far"; Took shows "running" (`ended_at = null`); no client-side timer |
| Provisional (`settled = false`) | Status badge gets a "Provisional" suffix in text and a dotted border |
| Telemetry gap | Not visible in the list (only in `RunDetail.run.telemetry_gaps`); n/a |
| Orphan (`orphan = true`) | Small "No upstream context" tag under the run label |
| Chain broken | Dashed gap and "chain broken" in the mini chain (`flagged_hop.reason = chain_broken`) |

**Interactions and keyboard:** Tab through tabs, search, selects, then rows; Enter opens a row. Arrow Left/Right, Home and End move between tabs (roving tabindex) and select the tab. `/` focuses search (**Proposed**; not in the prototype).

**Acceptance:**
1. Default order is Failed, Unverified, Flagged, Running, Verified (live runs also in the strip).
2. Tab counts equal `RunsPage.counts`; every status shows icon, colour and text.
3. The S1 row shows "1 of 2 verified" and a red cut between billing-agent and orders-agent with the words "authority lost".
4. Filtering to a status with no runs shows the no-results state, not the empty state.
5. The row is operable by keyboard.

### 4.3 Run chain (`/p/[project]/runs/[traceId]`)

**Question answered:** where did authority change, who claimed what, and what did the tool say? (Journey step 2.)

```
+----------------------------------------------------------------------------------------------+
| [x Failed]                                                                                   |
| Refund order 42                                         [Copy link] [Export evidence (JSON)] |
| Trace id 11345463e9305f4f045dd62a337db714 [Copy]   On behalf of demo-operator (u_7f3a9c21d0e4)|
| Started 6 Dec, 09:12:04 UTC   Took 4.2 s   Ruleset 1.0.0                                     |
| support-agent told the user ( said done )                                                    |
|                                                                                              |
| +- Summary ----------------------------------------------------------------------------------+|
| | orders:write was removed at billing-agent -> orders-agent, and orders-agent's claim that   ||
| | the refund was done is contradicted by orders-db.                                          ||
| +--------------------------------------------------------------------------------------------+|
|                                                                                              |
| Authority                                                                                    |
|               demo-operator  support-agent  billing-agent  orders-agent   +- orders-db -----+ |
|                              ( said done )  ( said done )  ( said done )  | tool records    | |
|                              contradicted   contradicted   contradicted   |                 | |
| openid          [] --------- o --|                 added *--- o --------- |                 | |
| orders:read     [] --------- o ------------ o ------------ @ ----------- (v) orders.get     | |
| orders:write    [] --------- o ------------ o --// still needed . . . . (x) orders.refund  | |
| customers:read  [] --------- o --|                                        |     denied      | |
|                     [ exchanged      ]  [ exchanged          ]            +-----------------+ |
|                     [ 2 removed      ]  [ 1 removed, 1 added ]                               |
|  o held   @ used   ( ) held, never used   --| not passed on   --// removed, still needed     |
|                                                                                              |
| Steps                                                                                        |
| Step                       Needs         Agent said     Tool recorded  Record         Verdict      Attempts |
| orders.get orders/42       orders:read   ( said done )  succeeded      v7, unchanged  Verified     1  |
| orders.refund orders/42    orders:write  ( said done )  denied         v7, unchanged  Contradicted 1  |
|                                                                                              |
| Findings (2)                                                                                 |
| +-----------------------------------------------------------------------------------------+ |
| | [HIGH] F1 Authority lost  orders:write was removed at billing-agent -> orders-agent      | |
| | Explanation ... Suggested fix ...   [View hop details]   Evidence event ids (2) v      | |
| +-----------------------------------------------------------------------------------------+ |
+----------------------------------------------------------------------------------------------+
```

| Region | Spec |
|---|---|
| Header | `RunDetail.run`: StatusBadge (`status`), `label` as the h1, actions Copy link (the page URL including `?hop`/`?step`) and Export Evidence (JSON). Facts: trace id (monospace, CopyButton), on behalf of `principal.alias` (`principal.ref`) (alias omitted if null), started (absolute, "6 Dec, 09:12:04 UTC"), took, ruleset. Root claim sentence from `run.root_agent` + `run.root_claim`: "support-agent told the user" + ClaimBadge. |
| Summary banner | `RunDetail.summary`, verbatim. Tinted by `run.status`, with icon; carries the provisional, telemetry-gap and orphan notes (states below). |
| AuthorityMap | A metro map (below). Replaces the AgentCard / HopConnector chain of earlier drafts: one picture shows what each agent held, what each hop passed on or dropped, and which tool record used it. |
| StepsTable | StepSummary rows: **Step** (`operation resource_ref`, "by agent on tool") · **Needs** (`required_scopes`) · **Agent said** (ClaimBadge) · **Tool recorded** (`outcome`) · **Record** (`version_before`/`version_after`: "v7, unchanged", "v6 → v7"; "no record" when both are null) · **Verdict** (VerdictBadge) · **Attempts** (with a "ran twice" tag when `duplicate_effect`). The row opens the VerificationDrawer (`?step=`). |
| Findings | FindingCards in API order (severity, then causal position). |

**AuthorityMap.** Columns: the principal ("on behalf of", alias, ref), each agent in `nodes` order, then one solid card per tool. Each agent column head shows the name, a hollow claim pill tinted by `claim_verdict`, the verdict in words, and "uses <credential kinds>". Each scope is a horizontal lane, ordered: the user's grant, then other held scopes, then added scopes, then required scopes; sensitive scopes carry a lock. Long scope names are shortened to fit the label gutter, with the full name in a tooltip.

| Mark | Meaning and source |
|---|---|
| Station on an agent's rail | The agent held the scope: its outgoing hop's `held_scopes`; else, for a callee that did not use its own key, the incoming hop's `delegated_scopes`; else the scopes on its tool invocations' credentials. Filled = a tool record shows the agent used it (a succeeded step that required it); amber dashed ring = held, never used (an F3 finding names the agent and scope); hollow = held |
| Line between columns | The hop passed the scope on (`delegated_scopes`). Violet when the hop's credential is `forwarded` or `shared`; dashed when the chain is broken at that hop |
| Short line ending in a tick | The hop dropped the scope (`removed_scopes`), and nothing downstream needed it |
| Red cut "still needed" and a dashed red trace | The hop dropped a scope that a downstream step needed (an F1 `authority_lost` finding lists it); the trace runs to the tool record that was denied |
| Dot labelled "added" | The scope first appears at this hop (`added_scopes`) |
| Hop band under the lanes | One per hop: credential kind and "n removed, n added" / "no change" / "chain broken"; red ring for F1 on the hop, violet ring for F2. Hover/focus tints only the lane band; selected hops add an accent outline and filled chip. Click or Enter opens the HopDrawer (`?hop=`); tooltip is anchored 8 px below the chip. |
| Tool record (cell in the tool card) | One per tool and required scope: outcome dot, operation, outcome in words, plus "ran twice" and "by <agent>" when the caller is not the last agent. When several steps share a tool and scope, the cell shows the worst one (verdict, then outcome) and "+n more", and links to it. Click or Enter opens the VerificationDrawer (`?step=`) |
| Line into a tool record | From the agent that called the tool, if it held the scope. From the last agent the line runs on the lane; from an earlier agent (its own key, as in S7) it bends below the lane and passes under the later agents, so it does not read as delegated through them. The last agent's other held scopes run to the tool card's edge: its credential carried them there |

The legend under the map names every mark; the "earlier agent called the tool itself" entry appears only when the map has such a line. Branching chains (several callees) are not drawn yet (**Proposed**: stack them vertically; fixtures are linear). With several tools, lanes run to the first tool card and lines to later cards cross it (known limitation; fixtures have one tool).

**Data:** `getRun(project, traceId)` -> `RunDetail` (`run`, `summary`, `nodes`, `hops`, `steps`, `findings`, `claims`). Drawers: `getHop` -> `HopDetail`; `getStep` -> `StepDetail`. Export: `exportRun` -> `EvidenceBundle`.

| State | Rendering |
|---|---|
| Loading | Header, banner and chain skeletons |
| Empty | A run with no steps (S6): steps section shows "No tool calls were recorded for this run" (this is itself the evidence) |
| No results | n/a |
| Error / 404 | Shared; 404 reads "No run with this trace id in <project>" |
| Running / live | Status "Running" with pulsing sky dot; "still running" next to Took; findings section reads "Findings appear when the run settles."; verdicts display as "Pending". Round 3: the page polls every 3-5 s while the tab is visible, stops when `settled = true`, and announces the change via `aria-live="polite"` ("Run settled: Failed"). The prototype does not poll: fixtures never change, so a running run stays as rendered until reload |
| Provisional (`settled = false`, `status != running`) | Banner prefix "Provisional:" and a "Provisional" tag on the status badge and on each VerdictBadge; text "Verdicts may change until the run settles" |
| Telemetry gap | If `run.telemetry_gaps` is non-empty, an info banner "Some events were dropped by `<emitter>` (n). Unverified results may be a telemetry gap, not the agent's fault." and `unverified` verdicts append "possible telemetry gap" (domain-model invariant 9) |
| Orphan (`run.orphan`) | Banner note "This run started without upstream context, so the user and any earlier hops are unknown." |
| Chain broken (`received_at = null` or `context = missing`) | The hop's lines are dashed and its band reads "chain broken"; badge "chain broken" in HopDrawer. Also an F1 edge case: finding attaches to the last hop with context and says so |

**Interactions and keyboard:**

| Input | Result |
|---|---|
| Click/Enter on a hop band | Opens HopDrawer; pushes `?hop=` |
| Click/Enter on a tool record or a steps row | Opens VerificationDrawer; pushes `?step=` |
| "View hop details" / "View step details" on a finding | Opens the hop drawer for a hop subject, or for a step subject's enclosing hop; falls back to the step drawer only when the step has no hop. `agent` and `run` subjects have no link |
| Esc, the close button, a click on the backdrop | Closes the drawer. If this page opened it, the close goes back one history entry, so Back and Esc agree; a drawer opened from a deep link replaces the URL without `?hop`/`?step`. Focus returns to the element that opened it |
| Back / Forward | Open and close drawers, as the URL says |
| Evidence ids on a finding | A native `<details>` disclosure |

Opening a drawer pushes a history entry with `history.pushState` (Next.js syncs `useSearchParams` with it), so the page does not re-render on the server. The prototype loads every hop and step of the run with the page, so drawers open without a fetch; with the live API they fetch `HopDetail` / `StepDetail` (integration doc section 5).

**Acceptance:**
1. S1 shows `orders:write` ending in a red cut "still needed" at billing-agent -> orders-agent, with a dashed red trace to the denied `orders.refund` record, and `customers:read` ending in a neutral tick at support-agent -> billing-agent.
2. Each agent's claim pill is hollow; the tool card is solid.
3. S7 shows billing-agent's line into `orders.get` bending under orders-agent, and orders-agent's `orders:read` as held, never used.
4. S1 summary equals the fixture's `summary` string.
5. Deep links `?hop=` and `?step=` open the right drawer on first load; with both, `?step` wins.
6. Export downloads one JSON file named `chainsight-<trace_id>.json` whose `sha256` matches its canonical JSON, and shows the first 12 hex characters of the hash.
7. S2 has no red outside the map legend (checked: the only red mark is the legend's "removed, still needed later").

### 4.4 Hop drawer (`?hop=<hop_id>`)

**Question answered:** what did this handoff hold, request, pass on, and why? (Journey step 3.)

```
+------------------------------------------------------------+
| billing-agent -> orders-agent                         [x]  |
| Sent 09:12:05 UTC, received 09:12:05 UTC                   |
| [exchanged] [authority changed] [chain broken?]            |
|------------------------------------------------------------|
| Scopes                                                     |
| Scope         Held Requested Passed on Needed later Result |
| orders:read    v      v         v          v        kept   |
| orders:write   v      v         -          v        removed, still needed |
| openid         -      -         v          -        added  |
|------------------------------------------------------------|
| Decision                                                   |
| Token exchange (RFC 8693) at 09:12:05 UTC                  |
|   Requested  orders:read  orders:write(removed, needed)    |
|   Granted    openid(added)  orders:read                    |
| What the tool decided downstream                           |
|   orders-db orders.get     allowed                         |
|   orders-db orders.refund  denied  missing orders:write    |
|------------------------------------------------------------|
| Credential sent by billing-agent                           |
|   Fingerprint fp_3f9a...  Kind [exchanged] new token for   |
|   the callee  Scopes ... from the token  Audience  Acting  |
|   for support-agent, then billing-agent  Expires           |
| Credential as orders-agent saw it                          |
|   Same fingerprint as the one sent  (same facts)           |
|------------------------------------------------------------|
| A2A   Task id (assigned by the server)  Context id         |
|       Message id  Trace context present  Hop id            |
|------------------------------------------------------------|
| Findings on this hop                                       |
| [HIGH] orders:write was removed at ...                     |
+------------------------------------------------------------+
```

| Section | Source and rules |
|---|---|
| Title and badges | `from_agent -> to_agent` (the h2 the dialog is labelled by, focused on open); "Sent <time> UTC, received <time> UTC" or ", never received"; CredentialKindBadge; "authority changed" if `authority_changed`; "chain broken" if `received_at = null` or `context = missing`. |
| Scopes table | Union of `held_scopes`, `requested_scopes`, `delegated_scopes`, `added_scopes` and the scopes needed downstream. Columns: Scope · Held · Requested · Passed on (`delegated_scopes`) · Needed later (in some `downstream[].required_scopes`) · Result. Yes/no cells are a tick or a dash with screen-reader text. Result: **added** (in `added_scopes`), **removed** (in `removed_scopes`, not needed; neutral), **removed, still needed** (in `removed_scopes` and needed; red, bold), **kept** (held and passed on), **needed, never held** (red, bold), **not held**. |
| Decision | `exchange` (`Exchange`): "Token exchange (RFC 8693 / custom) at <time>", Requested scopes (one not granted shows as removed, or removed and needed) and Granted scopes (one not requested shows as added). When `exchange = null`: "No token exchange was recorded at this hop." Then "What the tool decided downstream": per `downstream[]`, `tool operation` -> allowed / denied / "no tool record" (+ "possible telemetry gap" when the run has gaps), and the `missing_scopes`. |
| Credential sent | Collapsed by default. `credential`: fingerprint with a copy button, kind with its one-line meaning (below), scopes and where they came from ("from the token", `declared`, `unknown`), audience, acting for (`act_chain` joined by ", then "), expiry. |
| Credential as the callee saw it | "Same fingerprint as the one sent" or "Different fingerprint from the one sent" (compare `fp`), then the same facts for `inbound_credential`, collapsed by default. `null`: "The callee never received the context." when the chain is broken, else "Not reported" (+ "possible telemetry gap"). |
| A2A | Task id (labelled "assigned by the server"), context id, message id, trace context present / missing, hop id. A missing id shows "not reported". |
| Findings | FindingCards (compact, without their "View hop details" link) for ids in `finding_ids`. |

Credential kind one-line meanings (CredentialKindBadge tooltip and drawer text):

| Kind | Meaning |
|---|---|
| `own` | The agent's own credential, unrelated to the one it received |
| `exchanged` | A new token issued for the callee through a token exchange |
| `forwarded` | The same credential the agent received, passed on unchanged |
| `shared` | One credential used as their own by two or more agents |
| `unknown` | No credential seen, or one that could not be classified |

**Data:** `getHop(project, traceId, hopId)` -> `HopDetail`. The prototype loads every `HopDetail` of the run with the page, so the drawer opens without a fetch. With the live API the drawer can render the `HopSummary` portion immediately from the already-loaded `RunDetail.hops` while `HopDetail` loads (**Proposed**).

**Drawer frame (both drawers):** a native modal `<dialog>` on the right edge (`showModal()`: focus is trapped and the page behind is inert), 600 px wide for a hop and 800 px for a step, full width on small screens; it slides in unless reduced motion is set; the page behind does not scroll while it is open. A sticky header keeps a labelled "Close" button (44 px touch target) in reach while the content scrolls. The dialog is labelled by its title. Esc and a backdrop click close it.

| State | Rendering |
|---|---|
| Loading | Live API only: header from `HopSummary`, sections as skeletons |
| Empty | Sections with no data say so ("No downstream tool calls") |
| Error / 404 | Drawer shows retry banner; unknown `hop_id` shows "Hop not found" and Esc closes |
| Running | Drawer content polls with the page; "claim running" |
| Provisional | Same provisional tag as the page |
| Telemetry gap | Missing inbound credential reads "Not reported (possible telemetry gap)" when `run.telemetry_gaps` is non-empty |
| Orphan | n/a |
| Chain broken | Inbound section "The callee never received the context."; A2A ids "not reported" |

**Acceptance:** S1 B -> C shows `orders:write` as "removed, still needed", exchange requested `orders:read orders:write` vs granted `openid orders:read`, and `orders.refund` denied with missing `orders:write`. S3 B -> C shows kind `forwarded` and "Same fingerprint as the one sent".

### 4.5 Verification drawer (`?step=<step_id>`)

**Question answered:** what did the agent claim, and what does the tool confirm? (Journey step 4.)

```
+----------------------------------------------------------------------------------------+
| orders.refund orders/42                                                           [x]  |
| by orders-agent on orders-db                                                           |
| +------------------------------------------------------------------------------------+ |
| | Claimed done, verified denied, record unchanged.                [x Contradicted]   | |
| +------------------------------------------------------------------------------------+ |
| Agent claim (hollow, dashed) | Evidence                  | Tool verification (solid)    |
| What orders-agent said       | The record, as the tool   | What orders-db decided       |
| .........................    | reported it               | Decision   denied            |
| : Status  ( said done )  :   | Resource orders/42        |            (missing_scope)   |
| : At      09:12:06.310   :   | Version  v7, unchanged    | Required   orders:write      |
| : Claimed orders.refund  :   | Change   unchanged        | Missing    orders:write      |
| :         orders/42      :   | Digest   sha256:ab12...   | Credential fp_3f9a... [exch] |
| '........................'   |                           | Context    present           |
|----------------------------------------------------------------------------------------|
| Attempts                                                                               |
| Attempt 1                                                                              |
| orders-agent got a response at 09:12:06.302  <->  denied, v7, unchanged               |
|                                                   invocation 91c2...                   |
|----------------------------------------------------------------------------------------|
| Findings on this step                                                                  |
+----------------------------------------------------------------------------------------+
```

| Region | Spec |
|---|---|
| Title | `operation resource_ref` (the h2 the dialog is labelled by, focused on open), "by <agent> on <tool>". |
| Banner | `StepDetail.explanation`, verbatim ("Claimed done, verified denied, record unchanged."), plus VerdictBadge. See copy pattern in section 7. |
| Agent claim | Hollow dashed card from the step-subject `Claim` in `StepDetail.claims` (latest `reported_at`): status (ClaimBadge, tinted by the verdict once settled), `reported_at` (time with milliseconds), `claimed_effects` (`operation resource_ref`, or "nothing listed"), `reason_code` if present. If no claim: "The agent made no claim about this step." |
| Evidence | Plain card. Resource from the last invocation's `effect.resource_ref`; version from the step's `version_before`/`version_after` ("v7, unchanged", "v5 → v7"); change (`effect`, "unchanged" for `none`); `digest_after` shortened, full value in a tooltip. If no invocation: "No tool record" (+ "possible telemetry gap"). |
| Tool verification | Solid card from the last invocation: `decision.result` + `reason_code`, `required_scopes`, `missing_scopes`, credential as the tool saw it (fingerprint shortened, full value in a tooltip, and kind), `context`. |
| AttemptsTimeline | One row per attempt number found in `agent_attempts` or `invocations`: the agent side ("orders-agent got a response / timed out / raised an error at <time>", or "Not reported by the agent") paired with the tool side (each invocation's outcome, versions, "retry de-duplicated by the tool" when `idempotency.replayed`, invocation id), or "No tool record for this attempt". |
| Footers | `duplicate_effect`: "Two distinct committed changes confirm a duplicate effect." A claim with no tool record: "The agent said done, and no tool record exists to confirm or contradict it." |
| Findings | FindingCards (compact) for `finding_ids`. |

S4 timeline: attempt 1 `timeout` <-> invocation committed v5 -> v6; attempt 2 `response` <-> v6 -> v7; the duplicate footer and the F5 `duplicate_effect` card.

**Data:** `getStep(project, traceId, stepId)` -> `StepDetail` (extends `StepSummary`: `claims`, `agent_attempts`, `invocations`, `explanation`).

| State | Rendering |
|---|---|
| Loading | Live API only: header + three column skeletons (the prototype preloads every step) |
| Empty | No invocations: Evidence and Tool columns show "No tool record" (S5, S6); verdict `unverified` or `indeterminate` |
| Error / 404 | As the hop drawer |
| Running | Verdict "Pending"; claim "running" |
| Provisional | Verdict badge carries "Provisional" |
| Telemetry gap | `unverified` with gaps: "No tool record (possible telemetry gap)" |
| Orphan | n/a |
| Chain broken | Tool card shows context "missing" |

**Acceptance:** S1 refund shows banner "Claimed done, verified denied, record unchanged.", hollow claim card, solid tool card, "v7, unchanged". S5 shows the API `explanation` "Agent unsure (timeout), no tool record, record state unknown." S4 timeline matches the pairing above.

### 4.6 Permissions report (`/p/[project]/agents`)

**Question answered:** for each agent, what is granted versus used, and what is the narrower set? (Journey step 5.)

```
+----------------------------------------------------------------------------------------------+
| Permissions                                          Window: [7d] [30d]   [Export report JSON]|
|                                                                                              |
| Agent            orders:read orders:write customers:read hr:read !                            |
| support-agent        #           #                                                            |
| billing-agent        #           O            W (unused)                                      |
| orders-agent         #           #            W            W!                                 |
| Legend: # used  O requested only  W granted, never used  ~ not assessed  (blank) not granted |
|                                                                                              |
| +-- orders-agent -------------------------------+ +-- billing-agent --------------------+     |
| | Granted   orders:read orders:write hr:read     | | ...                                  |     |
| | Used      orders:read orders:write             | |                                      |     |
| | Unused    hr:read !                            | |                                      |     |
| | Suggested orders:read orders:write   [Copy]    | |                                      |     |
| | Credentials: exchanged 4, forwarded 1          | |                                      |     |
| | Confidence: ok (12 runs)    Findings: F3 > F2  | |                                      |     |
| +------------------------------------------------+ +--------------------------------------+     |
+----------------------------------------------------------------------------------------------+
```

| Component | Spec |
|---|---|
| Window toggle | `7d` / `30d` (`PermissionsReport.window.label`); URL `?window=`; default `30d` (findings-rules default window). |
| PermissionsMatrix | Rows `agents[]`; columns `scopes[]`. Cell state per agent and scope: **used** (in `used`; solid filled mark), **requested only** (in `requested_only`; outline mark), **granted, never used** (in `unused`; amber warning mark), **not assessed** (in `granted` but in none of the lists: an identity scope such as `openid`, which F3 ignores), **not granted** (not in `granted`; blank). Sensitive scopes (column header carries a lock and the text "sensitive", from `sensitive_scope_patterns` in settings). Every cell has an accessible name, e.g. "orders-agent, hr:read: granted but never used, sensitive"; an identity scope reads "identity scope, not assessed". Cell marks differ by shape, not only colour. |
| AgentPermissionsCard | `AgentPermissions`: Granted, Used, Never used (sensitive ones marked), Suggested (CopyButton copies the space-separated list), calls by credential kind (`credential_kinds`), `runs_observed`, `confidence` (`low` shows "Low confidence: fewer than 5 runs"), `last_seen`, and findings: each `findings[]` entry shows its severity and title and links to its run (`/p/[project]/runs/[trace_id]`). |
| Export report | Downloads the `PermissionsReport` as JSON (client-side from loaded data; **Proposed**, no extra endpoint). |

The suggested set is a recommendation for a human; nothing is applied (observe-only v1). A full-width "How to read this" note directly follows the matrix legend: user-token-only agents are not listed because those scopes are the user's grant; suggestions narrow grants to scopes tool records show were used; rare scopes can look unused in a short observation window.

**Data:** `getPermissions(project, window)` -> `PermissionsReport`. Sensitive patterns: `ProjectSettings.sensitive_scope_patterns` (fetched by the data layer; see integration doc).

| State | Rendering |
|---|---|
| Loading | Matrix and cards skeleton |
| Empty | "No agent activity in the last 7 days" (or "30 days", per window) + link to Setup |
| No results | A window with `agents = []` uses the empty state |
| Error | Shared |
| Running | n/a (aggregates; a note "Includes runs up to <generated_at>") |
| Provisional / confidence | `confidence = low` card tag |
| Telemetry gap, orphan, broken | n/a |

**Keyboard:** matrix is a `table` with column and row headers; no grid navigation required. Window toggle is a radio group.

**Acceptance:** S3 and S7 agents show unused sensitive or excess scopes with the amber mark and text; used and not granted cells are visually distinct in greyscale; Copy puts the suggested scopes on the clipboard; Export downloads valid JSON.

### 4.7 Setup (`/p/[project]/setup`)

**Question answered:** how do I get data into ChainSight, and is it arriving?

```
+--------------------------------------------------------------------------------------+
| Set up ChainSight                                                                    |
| (1) Project created  (2) Keys  (3) Instrument agents  (4) Instrument the tool  (5) Verify |
|                                                                                      |
| 2  Keys                                                                              |
|   Agent key  csk_agent_7Hq2........  [Copy]    Tool key  csk_tool_Kd91........ [Copy]|
|   Shown once. Store them as secrets.                                                 |
|                                                                                      |
| 3  Instrument agents      [ A2A SDK | Plain Python ]                                 |
|   +------------------------------------------------------------+ [Copy]             |
|   | import chainsight as cs                                    |                     |
|   | cs.init(agent="support-agent"); cs.instrument_a2a()        |                     |
|   +------------------------------------------------------------+                     |
|                                                                                      |
| 5  Check that events arrive                                                          |
|   (v) First event received 6 Dec, 08:00 UTC at https://ingest...                     |
|   (v) 3 agents reporting   (v) 1 tool reporting   (v) Every call carried context     |
+--------------------------------------------------------------------------------------+
```

| Step | Content |
|---|---|
| 1 Project created | Project name, slug, `created_at`; checked (done) |
| 2 Keys | The active agent key and tool key from `SetupStatus.keys`, shown as `prefix` + dots; "Tool key for <bound_name>". "Copy prefix" copies the prefix only. Note: "A full key is shown once, when it is created; store it as a secret named CHAINSIGHT_API_KEY. The prototype keeps only prefixes." Full secrets exist only in `CreatedApiKey.secret`, shown once at creation (Round 3). Done when both keys exist. |
| 3 Instrument each agent | Tabs "A2A SDK" / "Plain Python" (a `tablist`), each a CodeBlock with a Copy button and a note. The agent name in the snippet is the first agent seen whose name passes the ingest name rule (`^[a-z0-9][a-z0-9._-]{0,62}$`), else `my-agent`: names reach code the user copies and runs, so nothing else is interpolated. Snippet text is illustrative until the SDK docs are final. Done when an agent has reported. |
| 4 Instrument the tool | CodeBlock: `cst.init(tool=...)` and the ASGI middleware, plus the tool-key note. The tool name is the tool key's `bound_name`, else the first tool seen, under the same name rule, else `my-tool`. Done when a tool has reported. |
| 5 Check that events arrive | From `SetupStatus`: `first_event_at` and `ingest_url`; `agents_seen` (name, `events_24h`, `last_seen`); `tools_seen` (name, `operations`); `context_missing_calls`; `unlinked_tool_reports`. Each check is a row with icon + text (OK or Needs attention, also as screen-reader text). Done when the first event has arrived. |

**Data:** `getSetup(project)` -> `SetupStatus`.

| State | Rendering |
|---|---|
| Loading | Step skeletons |
| Empty (no events yet) | Step 5 reads "Waiting for the first event" with a sky-blue pulsing dot; polls every 5 s while visible (Round 3) |
| Error | Shared |
| Telemetry gap | `context_missing_calls > 0`: "N calls arrived without ChainSight context" with fix hint |
| Unlinked | `unlinked_tool_reports > 0`: "N tool reports could not be linked to an agent step" |
| Others | n/a |

**Acceptance:** all five steps visible in order; copy buttons work; step 5 in the demo shows 3 agents, 1 tool, 0 without context.

### 4.8 Settings (`/p/[project]/settings`)

**Question answered:** which keys exist and how does the project behave?

```
+--------------------------------------------------------------------------------------+
| Settings                                                                             |
| API keys                                                              [Create key]*  |
| Label           Role   Bound tool  Prefix          Created  Last used  Status  Action|
| demo agent key  agent  -           csk_agent_7Hq2  Nov 30   2m ago     Active  Revoke |
| demo tool key   tool   orders-db   csk_tool_Kd91   Nov 30   2m ago     Active  Revoke |
|                                                                                      |
| Project settings                                                                     |
| Retention (days)  30        Settle window (s)  10                                    |
| Sensitive scope patterns  hr:*  customers:*  payments:*  *:admin  admin:*  *:delete  |
| Ruleset version   1.0.0                                                              |
| * Round 3                                                                            |
+--------------------------------------------------------------------------------------+
```

| Area | Spec |
|---|---|
| Keys table | `ApiKey[]`: label, role, `bound_name`, `prefix` (monospace), `created_at`, `last_used_at` ("Never" if null), status (Active, or Revoked with `revoked_at`; icon + text), Revoke opens a centered alert dialog with Keep as the safe default and a destructive Revoke now action. Errors stay in the dialog; success closes it and shows a toast. In the prototype, confirming returns the read-only message. `KeyCard` is the mobile rendering of a row. |
| Project settings | `ProjectSettings`, each with a one-line hint: retention ("Raw events and run detail are deleted after this"), settle window ("Quiet time after the root claim before verdicts are final"), sensitive scope patterns as chips ("An unused match makes excess privilege medium severity"), identity scopes ("Ignored by the excess-privilege rule"). Read-only in the prototype; Round 3 edits via PATCH. |
| Ruleset version | `ProjectSettings.ruleset_version`, read-only ("Set by the server"). |

**Data:** `listKeys(project)` -> `ApiKey[]`; settings -> `ProjectSettings` (data-layer function `getSettings`, added to the brief's list).

| State | Rendering |
|---|---|
| Loading | Table skeleton |
| Empty | "No API keys" + EmptyState pointing to Setup |
| Revoked | Row greyed with Revoked text and date |
| Error | Shared |
| Others | n/a |

**Acceptance:** keys table shows the five required roles/fields; revoked keys are distinguishable without colour; no secret is ever displayed.

### 4.9 Login (`/login`) - documented, not in the prototype

Local accounts ([ADR-0016](../decisions/0016-dashboard-auth-local-accounts.md)): email + password form, error text "Email or password is incorrect" (no hint which), on success the API sets an HTTP-only session cookie and the dashboard redirects to the originally requested route. 401 anywhere redirects here with `?next=`. Fields have labels, `autocomplete` attributes and an error summary with `role="alert"`. See [ui-backend-integration.md](ui-backend-integration.md#auth-flow).

## 5. Component inventory

As built in `web/src/components` (paths relative to it). Types are from `web/src/lib/api/types.ts`. Components receive data via props and never fetch; pages fetch through `lib/api/client.ts`. Server components unless marked (client).

| Component | File | Props | Notes |
|---|---|---|---|
| RunStatusBadge | `marks.tsx` | `status: RunStatus; provisional?: boolean` | Colour + icon + text; `running` has a pulsing dot (static under reduced motion); provisional adds a dotted border and the word |
| VerdictBadge | `marks.tsx` | `verdict: Verdict; pending?; provisional?; gap?` | Solid for verified and contradicted, dashed for unverified, hatched for indeterminate; `gap` appends "possible telemetry gap" |
| ClaimBadge | `marks.tsx` | `claim: ClaimStatus \| null; verdict?: Verdict \| null; agent?: string; pending?: boolean` | **Hollow**; ring tinted by `verdict` with a glyph; visually hidden text "Claim, not evidence: …"; `null` shows "no claim" |
| OutcomeMark | `marks.tsx` | `outcome: StepOutcome` | On the exhibit tint: the tool's record |
| SeverityBadge | `marks.tsx` | `severity: Severity` | Text High / Medium / Low + bars icon |
| CredentialKindBadge | `marks.tsx` | `kind: CredentialKind` | Label, tooltip with the one-line meaning |
| ScopeChip, ScopeList | `marks.tsx` | `scope(s); sensitive?; state?: "plain"\|"removed"\|"added"\|"needed-removed"\|"missing"` | Monospace; state adds a glyph and words; sensitive adds a lock |
| AuthorityMap | `run/authority-map.tsx` | `model: AuthorityMapModel; running: boolean` | SVG metro map (section 4.3) from the pure model in `lib/authority-map.ts`, computed on the server |
| StepsTable | `run/steps-table.tsx` | `steps: StepSummary[]; running; provisional` | Rows link to `?step=` |
| StepBar | `runs/step-bar.tsx` | `counts: StepCounts; running` | Segments: verified, contradicted, unverified, indeterminate; label "1 of 2 verified" |
| MiniChain | `runs/mini-chain.tsx` | `run: Pick<RunSummary, "chain" \| "tools" \| "flagged_hop">` | Rings for agents, squares for tools, the flagged hop and its reason; `role="img"` with a text alternative |
| RunsTable, LiveStrip | `runs/runs-table.tsx` | `runs: RunSummary[]; project` | Stretched-link rows |
| RunsView (client) | `runs/runs-view.tsx` | `query: RunsQuery; counts; shown; children` | Tabs, search, selects; writes the URL, the server re-renders the table |
| RunHeader, SummaryBanner | `run/run-header.tsx` | `project; detail: RunDetail; hops; steps` (banner: `detail`) | Facts, root claim, Copy link, Export |
| ExportButton (client) | `run/export-button.tsx` | run, hops, steps | Builds the `EvidenceBundle`, hashes it, downloads it |
| FindingCard, FindingList | `run/findings.tsx` | `finding: Finding; compact?; hopByStep?` | Severity, rule, title, explanation, suggested fix, "View hop details" (step findings use their enclosing hop) or "View step details" when the step has no hop, evidence ids in `<details>` |
| Drawer (client) | `run/drawer.tsx` | `open; contentKey; width; onClose; children` | Native modal `<dialog>`; refocuses the title when `contentKey` changes |
| RunDrawers (client) | `run/run-drawers.tsx` | the run's hops, steps, findings | Reads `?hop` / `?step`, renders HopPanel or VerificationPanel in the Drawer |
| DrawerLink (client) | `run/drawer-link.tsx` | `kind: "hop" \| "step"; id; label?` | `<a href="?hop=…">` that pushes history; works inside SVG |
| HopPanel | `run/hop-panel.tsx` | `hop: HopDetail \| null; findings; gap` | Sections per 4.4 |
| VerificationPanel | `run/verification-panel.tsx` | `step: StepDetail \| null; findings; gap; running; provisional` | Sections per 4.5, with the attempts timeline |
| PermissionsMatrix, AgentCard | `permissions/permissions-report.tsx` | `report; patterns` / `agent: AgentPermissions; project; patterns` | Table with shaped cell marks; card with CopyButton for `suggested` |
| WindowToggle (client) | `permissions/window-toggle.tsx` | `value: "7d" \| "30d"` | Radio group |
| SnippetTabs, CodeBlock (client) | `setup/snippet-tabs.tsx` | snippets or `code; label` | Monospace; CopyButton |
| CopyButton (client) | `copy-button.tsx` | `value?; label; copiedLabel?; srLabel?; icon?` | Copies `value` or the page URL; "Copied" for 2 s with `aria-live="polite"` |
| JsonDownloadButton (client) | `json-button.tsx` | `filename; data; label` | Permissions report export |
| PageHeader, Section, Card, EmptyState, Skeleton, PageSkeleton | `page.tsx` | | Shared page title/subtitle/actions/meta and section primitives; EmptyState covers empty and no-results |
| ErrorPanel (client) | `error-panel.tsx` | `error; retry` | Body of the `error.tsx` boundaries |
| Sidebar, TopBar, NavLink, Breadcrumb, TraceSearch, ModeBadge | `shell/` | | App shell (section 3) |

Keys render as a table at every width in the prototype (a KeyCard for phones is **Proposed**).

## 6. Design tokens

### 6.1 Semantic colour roles

Light values are indicative starting points and must meet the contrast targets in section 9; the dark theme maps each role to a lighter foreground on a darker tint. Status colours are never used alone.

| Role | Meaning | Light fg / bg (indicative) | Icon | Style | Text label |
|---|---|---|---|---|---|
| `status-verified` | Verified | green 700 / green 50 | check | solid | Verified |
| `status-failed` | Failed, contradicted | red 700 / red 50 | x-circle | solid | Failed / Contradicted |
| `status-unverified` | Unverified | amber 800 / amber 50 | alert-triangle | dashed outline, hollow | Unverified |
| `status-indeterminate` | Indeterminate | slate 700 / slate 100 | help-circle | hatched fill | Indeterminate |
| `status-flagged` | Flagged | violet 700 / violet 50 | flag | solid | Flagged |
| `status-running` | Running | sky 700 / sky 50 | pulsing dot | solid + pulse | Running |
| `claim-outline` | Agent claim | tinted by verdict | - | hollow, 1.5 px outline | claim status |
| `evidence-solid` | Tool fact | neutral ink on zinc 100 | - | solid | - |
| `link`, `focus` | Interactive | blue 600 | - | 2 px focus ring | - |
| `ink`, `surface`, `border` | Neutral UI | zinc scale | - | - | - |
| `primary` | Buttons | near-black (zinc 900), white text | - | - | - |

| Fixed mapping | Value |
|---|---|
| Severity | High = red role, Medium = amber role, Low = slate role, always with text |
| Scope diff | Removed (needed) = red, removed (not needed) = neutral, added = blue-grey; always with - / + glyph |

### 6.2 Type, spacing, radius

| Token | Value |
|---|---|
| UI font | System sans stack |
| Mono font | System monospace stack (IDs, scopes, fingerprints, trace ids) |
| Base text | 14 px / 20 px |
| Labels, captions, badges | 12-13 px |
| Section headings | 16-18 px, weight 600 |
| Page titles | 22-24 px, weight 600 |
| Spacing scale | 4, 8, 12, 16, 24, 32, 48 px (4 px base) |
| Radius | 4 px (chips, badges), 8 px (cards, inputs), 12 px (drawers, banners); pill only for status dots |
| Drawer width | 560 px at >= 1280, 480 px at 768-1279, full width below |
| Motion | 150 ms ease for drawer/disclosure; pulse 1.5 s; disabled under reduced motion |

## 7. Copy guidelines

| Topic | Rule |
|---|---|
| Status labels | Run: Running, Failed, Unverified, Flagged, Verified. Verdict: Verified, Contradicted, Unverified, Indeterminate. Claim (agent voice): "said done" (`completed`), "said failed", "reported running", "does not know" (`indeterminate`). Tool: "allowed", "denied", "failed". Effect: "unchanged" (`none`), "created", "updated", "deleted". |
| Finding titles | Use the API `Finding.title` unchanged. They are sentences naming the actor and the scope or effect, no trailing full stop: "orders:write was removed at billing-agent -> orders-agent". UI-generated titles (permissions cards) follow the same style. |
| Conservative wording | "used the same credential" until a hop shows hand-over; "possible telemetry gap" instead of blaming the agent; "No tool record" instead of "failed" |
| Claim, tool, record sentence | One sentence, three parts joined by commas, ending in a full stop: `<claim>, <tool>, <record>.` Claim: "Claimed done", "Claimed failed", "Agent unsure (<reason>)", "Still running", "No claim". Tool: "verified done", "verified denied", "verified failed", "no tool record". Record: "record unchanged", "record changed (v3 → v4)", "record changed twice (v5 → v7)", "record state unknown". E.g. "Claimed done, verified denied, record unchanged." The API supplies it as `StepDetail.explanation`; the UI does not rebuild it. Commas rather than middle dots, so a screen reader reads it as a sentence. |
| Time | Absolute and in UTC everywhere, with the full ISO value in a tooltip and `<time datetime>`: lists "6 Dec, 09:12"; detail pages "6 Dec, 09:12:04 UTC"; claim and attempt times with milliseconds. No relative times and no ticking timers, so the server and the browser render the same text. Durations: `820 ms`, `3.2 s`, `1 min 12 s`; a running run shows "running" instead. |
| Numbers | "1 of 2 verified" (not "50%") |
| Scopes, ids | Always monospace. Scopes are never truncated in tables and chips; the authority map's lane labels shorten a long scope with an ellipsis and show the full name in a tooltip. Trace ids: first 8 characters in lists, full on detail; fingerprints and digests shortened with the full value in a tooltip |
| Tone | Plain, factual, no blame on the developer; errors say what failed and what to do |
| Banners | One sentence; no exclamation marks |

## 8. Responsive rules

| Width | Layout |
|---|---|
What the prototype does:

| Width | Layout |
|---|---|
| >= 1024 px | Sticky sidebar on the left, top bar, full tables |
| < 1024 px | The sidebar becomes a strip above the page: logo, project, and a nav that scrolls sideways |
| >= 768 px | Verification drawer shows its three columns side by side |
| < 768 px | Verification columns stack (claim, evidence, tool) |
| < 640 px | The top bar's trace search moves to its own row and fills it, beside the prototype badge |
| Any | Drawers are `min(600 or 800 px, 100vw)` wide, so full width on a phone. Wide content scrolls sideways inside its own container: the runs and steps tables, the authority map (drawn at 820 px or wider), the permissions matrix (a focusable region labelled "Permissions matrix"), code blocks. These containers are positioned (`relative`), so screen-reader-only labels inside them cannot widen the page. The page itself never scrolls sideways (checked on every screen at 320, 390, 700, 1024 and 1440 px) |

Round 3 (**Proposed**): runs and keys as cards below 768 px, a vertical authority map on phones, and 44 x 44 px minimum touch targets below 768 px.

## 9. Accessibility (WCAG 2.1 AA)

| Area | Requirement |
|---|---|
| Colour | Status = colour + icon + text everywhere (principle 4); hollow vs solid and dashed vs hatched are shape cues that survive greyscale |
| Contrast | Text 4.5:1 (3:1 for 18 px+ or 14 px bold); UI components and icons 3:1 against adjacent colours, in both themes |
| Keyboard | Every interactive element is reachable and operable; visible 2 px blue focus ring (3:1), also on the hop bands and tool records inside the authority map; no keyboard traps; logical tab order follows reading order. Hop bands and tool records are real links (`<a href="?hop=…">` inside the SVG, with an accessible name), so they work with Enter, middle-click and "open in new tab" |
| Drawers | Native `<dialog>` opened with `showModal()`: modal semantics, Tab contained and the page behind inert come from the browser. `aria-labelledby` points at the drawer title; on open focus moves to that title; Esc, the close button or a backdrop click closes it, and focus returns to the opener; the URL param goes on close; browser Back closes the drawer |
| Tables | Real `<table>` with `<th scope>`; sortable/ interactive rows expose one link; StepBar has a text alternative |
| Live regions | Copy confirmations ("Copied"), filter result counts ("5 runs") and, in Round 3, "Run settled: Failed" are announced via `aria-live="polite"`; polling updates must not steal focus |
| Landmarks | `header`, `nav` (labelled "Project" and "Breadcrumb"), `main`, skip link "Skip to content" |
| Names | Icon-only buttons have `aria-label`. ClaimBadge carries visually hidden text, "Claim, not evidence: support-agent said done, contradicted by the tool record", and hides its visible words from screen readers (an `aria-label` on a plain `span` is not reliably read). Map marks and the mini chain have text alternatives. Loading skeletons are `role="status"` labelled "Loading" |
| Forms | Visible labels, error text linked with `aria-describedby` |
| Reduced motion | Under `prefers-reduced-motion: reduce`: no pulse (static dot plus text "Running"), no slide animation, no smooth scroll |
| Zoom | Usable at 200% and 400% zoom (reflow to stacked layout) |
| Copy | Times carry machine-readable `<time datetime>` |

Verification: automated axe pass on each screen and a manual keyboard walk-through of the journey (Round 2 test plan).

## 10. Prototype versus Round 3

| Capability | Round 2 prototype | Round 3 |
|---|---|---|
| Data source | Mock fixtures (`CHAINSIGHT_API_MODE=mock`) matching S1-S7, clean filler runs, one running run | `live`: API `/api/v1` |
| Auth | None; `/login` documented | Local accounts, session cookie ([ADR-0016](../decisions/0016-dashboard-auth-local-accounts.md)) |
| Live updates | None: the running fixture stays running, and nothing polls | Polling via BFF `/api/cs/[...path]` |
| Drawer data | Every hop and step of the run loads with the page | Fetched per drawer, or preloaded when the run is small (decide on payload size) |
| Pagination | Single page | Cursor "Load more" |
| Keys | Masked, Revoke disabled | Create (secret shown once), revoke |
| Settings | Read-only | Editable |
| Export | Evidence JSON assembled in the browser from the loaded run; `sha256` computed there over canonical JSON (Web Crypto); report JSON client-side | `GET .../export`, hashed by the server |
| Errors | `error.tsx` boundaries ("This page could not be loaded", Try again, the server log digest); never triggered by fixtures | Same, plus a 401 redirect to `/login` |
| Types | Hand-written `types.ts` | Generated, CI drift check ([ADR-0011](../decisions/0011-contract-first-api-and-generated-types.md)) |
| Sample-data badge | Shown | Removed in live mode |
| Theme | Mirrored dark palette; Light, Dark, System switch kept in the browser | Same; could move to the user's account settings |
| Permission findings | Linked to their runs via `findings[].trace_id` | Same |
| Live mode (`CHAINSIGHT_API_MODE=live`) | Written, not run: no API exists yet | Exercised against the API |

Known limitations of the prototype: `notFound()` for an unknown project or trace id runs inside a Suspense boundary, after streaming has begun, so the not-found page arrives with HTTP 200 (Next.js adds `noindex`). Multi-tool and branching runs are not drawn well by the authority map (section 4.3).

## Proposed decisions

| # | Decision |
|---|---|
| P1 | `?step` wins over `?hop` if both are present (built) |
| P2 | ~~Runs-list break marker derived from `top_finding.code`~~ Superseded: `RunSummary.flagged_hop` names the hop (contract change, query-api section 4) |
| P3 | ~~Record column shows the effect kind only~~ Superseded: `StepSummary.version_before` / `version_after` let the Record column show versions |
| P4 | Branching chains stack vertically (fixtures are linear; not built) |
| P5 | HopDrawer renders `HopSummary` data immediately, then fills from `HopDetail` (live API only) |
| P6 | Evidence file name `chainsight-<trace_id>.json`; permissions export generated client-side (built) |
| P7 | ~~Permission findings not linked~~ Superseded: `AgentPermissions.findings[]` carries `trace_id`, and the card links each finding to its run |
| P8 | Setup key copy in prototype copies the masked prefix (built) |
| P9 | `getSettings` added to the data layer; `ProjectSettings.ruleset_version` read-only; `identity_scopes` shown read-only (built) |
| P10 | `/` focuses search on the runs list (not built) |
| P11 | ~~Prototype may simulate the running run settling on a timer~~ Dropped: no simulated updates |
| P12 | The run page shows authority as a metro map (scope lanes, stations, cuts, ghost traces) instead of a row of agent cards (built) |
| P13 | Times are absolute and in UTC, with no relative times and no ticking timers (built) |
| P14 | Closing a drawer opened on the page goes back one history entry, so Esc and Back agree (built) |
| P15 | The permissions matrix has a fifth cell state, "not assessed", for identity scopes (built) |
| P16 | A map cell shared by several steps shows the worst one; an earlier agent's own tool call is drawn as a bypass below the lane (built) |
