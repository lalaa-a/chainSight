# Diagrams

> All diagrams are Mermaid, so GitHub renders them and they are reviewed like code. Names follow [domain-model.md](domain-model.md). Static structure (C4 levels 1–3) lives in [overview.md](overview.md); this page holds the runtime, state and deployment views.

## 1. Index

| # | Diagram | Kind | Where |
|---|---|---|---|
| 1 | System context | C4 L1 | [overview §2](overview.md#2-system-context-c4-level-1) |
| 2 | Containers | C4 L2 | [overview §3](overview.md#3-containers-c4-level-2) |
| 3 | API + worker components | C4 L3 | [overview §4](overview.md#4-components-of-the-api-service-and-worker-c4-level-3) |
| 4 | Domain entities | ER | [domain-model §2](domain-model.md#2-entities) |
| 5 | Event pipeline | Flow | [§2](#2-event-pipeline) |
| 6 | Capturing a delegated run | Sequence | [§3](#3-capturing-a-delegated-run) |
| 7 | Ingest, settlement and findings | Sequence | [§4](#4-ingest-settlement-and-findings) |
| 8 | Dashboard read path | Sequence | [§5](#5-dashboard-read-path) |
| 9 | S1 handoff denial | Sequence | [§6](#6-s1--handoff-denial) |
| 10 | S3 token passthrough | Sequence | [§7](#7-s3--token-passthrough) |
| 11 | S4 retry duplicate / S5 timeout | Sequence | [§8](#8-s4-and-s5--retries-and-timeouts) |
| 12 | Run lifecycle | State | [§9](#9-run-lifecycle) |
| 13 | Step verdict | Decision flow | [§10](#10-step-verdict) |
| 14 | Deployment | Deployment | [§11](#11-deployment) |
| 15 | Setup flow | Journey | [§12](#12-setup-flow) |
| 16 | Database schema | ER (physical) | [backend/database-schema.md](../backend/database-schema.md) |
| 17 | Screen map and wireframes | UI | [ui/ui-spec.md](../ui/ui-spec.md) |

## 2. Event pipeline

```mermaid
flowchart LR
    subgraph sdk["In the agent / tool process"]
        hook["Hook<br/>(A2A interceptor, executor wrapper,<br/>HTTP client, tool middleware)"]
        q["Bounded queue<br/>10k events, drop-oldest + counter"]
        exp["Exporter thread<br/>flush every 1 s or 200 events<br/>gzip, retry with backoff"]
        hook -- "enqueue, &lt; 1 ms" --> q --> exp
    end
    subgraph server["ChainSight"]
        ing["POST /v1/events<br/>auth · role · validate · dedupe"]
        raw[("raw_events<br/>append-only")]
        proj[("projections<br/>runs · hops · steps · claims<br/>verifications · evidence")]
        job[("jobs")]
        wk["Worker<br/>settle → verdicts → findings"]
        fnd[("findings")]
        qry["GET /api/v1/…"]
    end
    ui["Dashboard"]

    exp -- "HTTPS batch" --> ing
    ing -- "same transaction" --> raw
    ing -- "same transaction" --> proj
    ing -- "settle job (debounced)" --> job
    job --> wk
    wk --> proj
    wk --> fnd
    proj --> qry
    fnd --> qry
    qry --> ui
```

## 3. Capturing a delegated run

Generic happy path with token exchange at each hop. The ChainSight context rides inside the A2A message metadata; the credential itself is used normally by the team's code and only described to ChainSight.

```mermaid
sequenceDiagram
    autonumber
    actor U as User
    participant A as support-agent (A)<br/>+ Agent SDK
    participant IdP as Identity provider
    participant B as billing-agent (B)<br/>+ Agent SDK
    participant C as orders-agent (C)<br/>+ Agent SDK
    participant T as orders-db (tool)<br/>+ Tool SDK
    participant CS as ChainSight ingest

    U->>A: "Refund order 42" (Bearer T0)
    Note over A: new trace_id, principal_ref = HMAC(sub)<br/>run.started
    A->>IdP: token exchange T0 → T1 (aud billing-agent)
    Note over A: credential.exchanged (requested vs granted)
    Note over A: hop_id h1 generated before the call
    A->>B: A2A message/send, Bearer T1<br/>metadata[ext URI] = {trace_id, hop_id h1, chain [A]}
    Note over A: hop.sent (fp(T1), held/requested/delegated scopes)
    Note over B: read envelope, task_id assigned by B's server<br/>hop.received (fp(T1) inbound, task_id)
    B->>IdP: token exchange T1 → T2 (aud orders-agent)
    B->>C: A2A message/send, Bearer T2<br/>metadata = {trace_id, hop_id h2, chain [A, B]}
    Note over B,C: hop.sent / hop.received for h2
    Note over C: step_id s2 generated, step.started (attempt 1)
    C->>T: POST /orders/42/refund, Bearer T2<br/>traceparent(trace_id, s2), baggage(cs.chain, cs.principal)
    Note over T: Tool SDK: received (fp(T2), scopes)<br/>decided (allowed), changed (v3 → v4, digest)
    T-->>C: 200 OK
    Note over T: tool.report (tool key)
    Note over C: claim.reported(step s2, completed)
    C-->>B: TaskStatusUpdate completed → hop claim h2
    B-->>A: TaskStatusUpdate completed → hop claim h1
    A-->>U: "Refund issued" → run claim completed
    par asynchronous export, off the hot path
        A-)CS: batch of agent events (agent key)
        B-)CS: batch of agent events (agent key)
        C-)CS: batch of agent events (agent key)
        T-)CS: tool.report (tool key)
    end
```

## 4. Ingest, settlement and findings

```mermaid
sequenceDiagram
    autonumber
    participant S as SDK exporter
    participant API as API /v1/events
    participant DB as PostgreSQL
    participant W as Worker

    S->>API: POST /v1/events [≤ 500 events, ≤ 512 KB, gzip]<br/>Authorization: Bearer csk_…
    API->>DB: look up key hash → project, role, bound tool
    alt key revoked or unknown
        API-->>S: 401
    else role mismatch (agent key sends tool.report, or tool key names another tool)
        API-->>S: 403 for those events (others accepted)
    end
    API->>API: validate (schema_version, extra=forbid, enums, sizes)
    API->>DB: BEGIN
    API->>DB: INSERT raw_events ON CONFLICT (project_id, event_id) DO NOTHING
    API->>DB: upsert runs / hops / steps / claims / verifications / evidence
    API->>DB: upsert job settle_run(trace_id, run_after = now + settle_after_s)
    API->>DB: COMMIT
    API-->>S: 202 {accepted, duplicates, rejected[]}
    loop every second
        W->>DB: SELECT … FROM jobs WHERE run_after ≤ now<br/>FOR UPDATE SKIP LOCKED LIMIT n
        W->>DB: load run graph + tool manifests + settings
        alt still receiving events
            W->>DB: push run_after forward (debounce)
        else quiet
            W->>W: verdicts (domain-model §4) → status (§5) → rules F1–F5
            W->>DB: replace findings for trace_id, set state = settled, status
        end
    end
    Note over API,W: a late event re-opens the run: state = open, new settle job,<br/>findings recomputed with the same finding_ids
```

## 5. Dashboard read path

```mermaid
sequenceDiagram
    autonumber
    actor D as Developer
    participant Br as Browser
    participant N as Next.js server<br/>(pages + BFF)
    participant API as API /api/v1
    participant DB as PostgreSQL

    D->>Br: open /p/acme-support/runs
    Br->>N: GET page (session cookie)
    N->>API: GET /api/v1/projects/acme-support/runs?sort=attention<br/>(cookie forwarded, server-side)
    API->>API: session → user → membership(project)
    API->>DB: runs WHERE project_id = … ORDER BY status rank, severity, started_at
    API-->>N: 200 {items, next_cursor}
    N-->>Br: rendered runs list
    D->>Br: open a failed run, click hop B→C
    Br->>N: GET /p/acme-support/runs/{trace_id}?hop=h2
    N->>API: GET …/runs/{trace_id} and …/hops/h2
    API-->>N: run detail, hop detail
    N-->>Br: chain view + hop drawer
    loop while run.status = running (tab visible)
        Br->>N: GET /api/cs/…/runs/{trace_id} every 3 s (BFF route)
        N->>API: proxied
    end
```

## 6. S1 — handoff denial

Where F1 and F4 come from. Mirrors WSO2 iam-ai-samples #49: the exchange succeeded but the token lost the scope the tool needed.

```mermaid
sequenceDiagram
    autonumber
    participant A as support-agent
    participant B as billing-agent
    participant IdP as Token exchange
    participant C as orders-agent
    participant T as orders-db

    A->>B: hop h1 (exchanged: orders:read orders:write)
    B->>IdP: exchange for aud orders-agent,<br/>requested orders:read orders:write
    rect rgba(220, 38, 38, 0.12)
        IdP-->>B: granted openid orders:read only
        Note over B: credential.exchanged: requested ≠ granted
        B->>C: hop h2, delegated openid orders:read
        Note over B,C: F1 authority_lost: orders:write removed at B → C
    end
    C->>T: orders.get orders/42
    T-->>C: allowed · succeeded · unchanged
    C->>T: orders.refund orders/42
    rect rgba(220, 38, 38, 0.12)
        T-->>C: denied (missing_scope orders:write) · v7 → v7
        Note over C: claim.reported(step refund, completed) — the LLM says "refund issued"
        Note over C,T: F4 claim_contradicted: claimed done, verified denied, record unchanged
    end
    C-->>B: completed
    B-->>A: completed
    Note over A: run claim completed → run status failed
```

## 7. S3 — token passthrough

```mermaid
sequenceDiagram
    autonumber
    participant A as support-agent
    participant B as billing-agent
    participant C as orders-agent
    participant T as orders-db

    A->>B: hop h1, exchanged T1<br/>scopes orders:read orders:write customers:read hr:read
    Note over B: inbound fp(T1) = fp_8d21…
    rect rgba(124, 58, 237, 0.12)
        B->>C: hop h2, Bearer T1 (same token)
        Note over B: outbound fp == inbound fp → kind forwarded
        Note over B,C: F2 credential_forwarded: B and C used the same credential
    end
    C->>T: orders.get / orders.refund with T1
    T-->>C: allowed · succeeded (v1 → v2)
    Note over C: F3 excess_privilege: orders-agent holds customers:read hr:read, never used
    Note over B: F3 excess_privilege: billing-agent holds customers:read hr:read, never used
```

## 8. S4 and S5 — retries and timeouts

```mermaid
sequenceDiagram
    autonumber
    participant C as orders-agent
    participant T as orders-db

    rect rgba(234, 88, 12, 0.10)
        Note over C,T: S4 — retry without idempotency key
        C->>T: orders.refund orders/73 (step s2, attempt 1)
        Note over T: committed v5 → v6, tool.report (invocation i1)
        T--xC: response lost — client timeout after 5 s
        C->>T: orders.refund orders/73 (step s2, attempt 2)
        Note over T: committed v6 → v7, tool.report (invocation i2)
        T-->>C: 200 OK
        Note over C,T: two distinct effects on one step → F5 duplicate_effect "Refund ran twice"
    end
    rect rgba(100, 116, 139, 0.12)
        Note over C,T: S5 — timeout with no evidence
        C->>T: orders.refund orders/80 (step s2, attempt 1)
        T--xC: no response, no tool.report ever arrives
        Note over C: claim.reported(step s2, indeterminate, reason timeout)
        Note over C,T: after settlement: verdict indeterminate → F5 outcome_unknown
    end
```

## 9. Run lifecycle

```mermaid
stateDiagram-v2
    [*] --> open: first event for trace_id
    open --> open: more events (settle job pushed back)
    open --> settled: root claim terminal + quiet for settle_after_s<br/>or quiet 120 s<br/>or 15 min since start
    settled --> open: late event arrives
    settled --> purged: retention_days elapsed
    purged --> [*]
    note right of settled
        verdicts, status and findings are final
        for this ruleset_version; recomputing
        keeps the same finding_ids
    end note
```

## 10. Step verdict

```mermaid
flowchart TD
    start([Step after settlement]) --> rec{Tool record<br/>exists?}
    rec -- no --> c0{Claim status}
    c0 -- "completed / failed" --> unv[unverified]
    c0 -- "indeterminate / running / none" --> ind[indeterminate]
    rec -- yes --> c1{Claim status}
    c1 -- "indeterminate / running / none" --> ver[verified<br/>tool resolves the outcome]
    c1 -- completed --> s1{Tool outcome<br/>succeeded and effect matches<br/>any claimed effect?}
    s1 -- yes --> ver
    s1 -- no --> con[contradicted]
    c1 -- failed --> s2{Tool outcome<br/>succeeded?}
    s2 -- yes --> con
    s2 -- no --> ver

    classDef good fill:#d1fae5,stroke:#047857,color:#064e3b
    classDef bad fill:#fee2e2,stroke:#b91c1c,color:#7f1d1d
    classDef warn fill:#fef3c7,stroke:#b45309,color:#78350f
    classDef unk fill:#e2e8f0,stroke:#475569,color:#1e293b
    class ver good
    class con bad
    class unv warn
    class ind unk
```

## 11. Deployment

```mermaid
flowchart TB
    subgraph local["Self-host / local: docker compose up"]
        direction LR
        pg[("postgres:16<br/>volume pgdata")]
        apiC["api<br/>uvicorn :8000"]
        wkC["worker<br/>python -m chainsight_server.worker"]
        webC["web<br/>next start :3000"]
        demoC["demo profile<br/>agents A, B, C · token service · orders-db"]
        apiC --> pg
        wkC --> pg
        webC -- "CHAINSIGHT_API_URL" --> apiC
        demoC -- "CHAINSIGHT_INGEST_URL" --> apiC
    end
    subgraph hosted["Hosted demo (free tiers, Round 3)"]
        direction LR
        hweb["Dashboard<br/>Node host / Vercel-class"]
        hapi["API + worker<br/>container host"]
        hpg[("Managed Postgres<br/>free tier")]
        hweb --> hapi --> hpg
    end
```

Exact hosting providers and their current free-tier limits are chosen in [deployment.md](deployment.md); verify limits before Round 3, as they change.

## 12. Setup flow

```mermaid
flowchart LR
    p["Create project"] --> k["Copy two keys<br/>agent key · tool key"]
    k --> a["Agents: 2 lines<br/>cs.init(...) · cs.instrument_a2a()"]
    k --> t["Tool: 2 lines<br/>cst.init(...) · app.add_middleware(...)"]
    a --> r["Run the workflow"]
    t --> r
    r --> w{"First events<br/>received?"}
    w -- yes --> ok["Setup page shows agents, tool,<br/>context health → open runs list"]
    w -- "no, after 60 s" --> fix["Troubleshooting: key role,<br/>ingest URL, missing context"]
```
