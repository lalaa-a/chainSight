# SDK design

> **Status:** Draft for Round 2 · **Owner:** WS1

Design for the Python SDK in `sdk/python/`. The core (§6), the agent surface (§3.1), the tool surface (§3.2) and the A2A adapter (§3.3) are implemented. Everything marked **Proposed** is a choice made here, not settled elsewhere. Canonical inputs: [context-propagation.md](../architecture/context-propagation.md) (wire format), [domain-model.md](../architecture/domain-model.md) (names, enums), [findings-rules.md](../architecture/findings-rules.md) (scenarios S1–S7). Event wire schema and endpoints: [ingest-api.md](../api/ingest-api.md).

Decisions this design implements: [ADR-0002](../decisions/0002-observe-and-verify-only-fail-open.md) (observe only, fail open), [ADR-0004](../decisions/0004-context-propagation-a2a-metadata-and-w3c-headers.md) (context), [ADR-0005](../decisions/0005-credential-fingerprints-keyed-hmac.md) (fingerprints), [ADR-0006](../decisions/0006-role-scoped-ingest-keys.md) (role keys), [ADR-0013](../decisions/0013-metadata-only-privacy-model.md) (metadata only), [ADR-0014](../decisions/0014-one-python-package-two-sdk-surfaces.md) (one package, two surfaces).

## 1. Goals and non-goals

| Goal | Non-goal |
|---|---|
| Two lines of setup per agent and per tool | Blocking, rewriting or authorizing any call |
| Never send a credential, prompt, message part, tool argument or tool result | Validating JWT signatures |
| Never raise into user code; never slow it noticeably | Issuing or proxying tokens |
| Framework-free core; adapters on top | Capturing payloads for debugging |

## 2. Package layout

One distribution `chainsight`, two import surfaces ([ADR-0014](../decisions/0014-one-python-package-two-sdk-surfaces.md)). Python 3.11 or later.

```text
sdk/python/chainsight/
├── __init__.py            # agent surface: init, instrument_a2a, start_run, step, claim, ...
├── core/
│   ├── context.py         # envelope, contextvars storage, W3C and A2A (de)serialisation
│   ├── ids.py             # trace_id, hop_id, step_id, invocation_id, event_id (UUIDv7)
│   ├── fingerprint.py     # HMAC-SHA256 fingerprints, principal_ref
│   ├── jwt.py             # unverified payload decode, keeps scope/scp, aud, act, exp only
│   ├── credential.py      # credential description, classification (context-propagation 7)
│   ├── exporter.py        # bounded queue, batching, gzip, retry, drop counter
│   └── config.py          # env + init() arguments, SDK config fetch
├── agent/                 # run, hop, step, claim, exchange (surface behind chainsight.*)
├── tool/                  # surface imported as chainsight.tool (alias cst)
├── adapters/
│   ├── a2a/               # client interceptor, executor wrapper, status-update mapping
│   ├── http/              # httpx client with traceparent/baggage injection
│   └── fastapi/           # ASGI middleware for the tool side
└── py.typed
```

| Install | Gives |
|---|---|
| `pip install chainsight` | core, agent, tool, `adapters/http`, `adapters/fastapi` code paths that need only `httpx` and the ASGI interface |
| `pip install "chainsight[a2a]"` | adds `a2a-sdk` (**pin the tested version range**) for `adapters/a2a` |
| `pip install "chainsight[fastapi]"` | adds FastAPI/Starlette for `adapters/fastapi` |

Imports: `import chainsight as cs` (agent), `import chainsight.tool as cst` (tool). Rule: `core` imports nothing from `agent`, `tool` or `adapters`; adapters import only `core` and their own framework.

## 3. Public API (Proposed signatures)

### 3.1 Agent surface

| Call | Purpose | Events emitted |
|---|---|---|
| `cs.init(api_key, agent, ingest_url=None, *, disabled=None)` | Configure the process; fetch `GET /v1/sdk/config` (salt, limits) in the background | none |
| `cs.instrument_a2a()` | Install the A2A client interceptor and the executor wrapper (§3.3) | `hop.sent`, `hop.received`, `claim.reported` |
| `cs.start_run(principal=None, alias=None, entry_operation="run", label=None, *, credential=None)` | Root agent only. Context manager (sync or async); creates `trace_id` and the root span. `credential` is the one the run acts with | `run.started` |
| `cs.credential(value, scopes=None, kind="own")` | Wrap an opaque credential so the SDK knows its scopes; returns a handle that behaves as the string | none |
| `cs.exchange(fn, subject_token, requested_scopes, *, method="rfc8693", audience=None)` | Call `fn(subject_token, requested_scopes)` (sync or async), then record the result | `credential.exchanged` |
| `cs.record_exchange(subject_token, requested_scopes, result_token, *, method, audience, granted_scopes)` | Record an exchange the developer already performed. `granted_scopes` is needed only for an opaque result | `credential.exchanged` |
| `cs.hop(to_agent, credential=None, *, protocol="http", requested_scopes=None, message_id=None, context_id=None)` | An outbound hand-off; returns `headers` (HTTP) and `metadata` (A2A) to send with it. The A2A adapter calls it for you | `hop.sent` |
| `with cs.serve(headers=None, *, metadata=None, credential=None, task_id=None, context_id=None):` | Handle an inbound call: context from A2A metadata first, then `traceparent`/`baggage`. The A2A adapter calls it for you | `hop.received` |
| `cs.current_credential()` | The credential received for the current hop (or the run's) | none |
| `with cs.step(tool, operation, resource_ref=None, idempotency_key=None, *, credential=None) as s:` | One logical tool operation; `credential` defaults to the one received | `step.started`, `step.finished` per attempt |
| `s.attempt()` | Context manager for each try inside a step; same `step_id`, `attempt` increments | `step.started`/`step.finished` |
| `cs.claim(status, subject=None, *, reason_code=None, claimed_effects=())` | What this agent says happened. `subject` may be a step handle | `claim.reported` |
| `cs.http_client(**kw)`, `cs.async_http_client(**kw)` | `httpx.Client`/`AsyncClient` with event hooks that inject `traceparent` and `baggage` and note the step attempt's HTTP status | none (the step emits) |
| `cs.headers()` | The same headers as a dict, for other HTTP libraries | none |

`traceparent`/`baggage` carry the trace id, the agent chain and the pseudonymous `principal_ref` (and alias, if set). Pass `only_hosts={...}` to `cs.http_client` when the same client also calls APIs that are neither your agents nor your tools (an LLM API, for example), so no ChainSight context reaches them.
| `cs.flush(timeout=5)`, `cs.shutdown()` | Send what is queued now (short scripts, tests); stop the exporter | none |

Argument rules:

- `status` is a `ClaimStatus` string: `running`, `completed`, `failed`, `indeterminate`.
- `subject` is `("run", None)`, `("hop", hop_id)` or `("step", step_id)`; the default is the current step, else the hop being served, else the run.
- `claimed_effects` is a list of `{tool, operation, resource_ref}`.
- `exchange(...)` takes the developer's own callable so ChainSight never touches the identity provider; it measures nothing but the token result.
- `cs.hop` reports `requested_scopes` from its argument, else from the exchange that produced the token (remembered, so a cached token reused in a later run keeps it), else as empty: a token passed on as it is asked for nothing. (Copying the delegated scopes there would count them as needed and hide F3 at the agent that forwarded them.)
- An exchange is sent when its token is first used: on `cs.hop` it carries that hop's `hop_id` (the hop it was made for, as in the S1 example); on a step, or never used before its run or served hop ends, it is sent with `hop_id: null`.
- Without a `credential`, `start_run` and `serve` describe a stand-in with a random fingerprint and `kind: unknown` (the server requires a credential object; the random value matches nothing). `principal_ref` keys `principal`, else the credential's JWT `sub`, else the credential itself.
- `hop.received` carries `parent_span_id: null`: the envelope names the hop, not the caller's parent span, and the server takes the hop's parent from `hop.sent`.
- `step` accepts `idempotency_key` as a **value the developer already sends** to the tool; the SDK forwards only `HMAC-SHA256(salt, "idempotency:" + SHA-256(key))` as 64 hex, never the raw key; the tool SDK computes the same value from the `Idempotency-Key` header, so the two match.
- `s.attempt()` is optional: attempt 1 begins with the step, so a `with cs.step(...)` block without it is attempt 1; the first `s.attempt()` is attempt 1 and later ones count up. On exception or timeout inside an attempt, `step.finished` is emitted with `response` = `timeout` or `error` and the exception is re-raised unchanged.

### 3.2 Tool surface

| Call | Purpose |
|---|---|
| `cst.init(api_key, tool, ingest_url=None, *, version="unversioned")` | Configure; publish the manifest in the background (`PUT /v1/tools/{tool}/manifest`), again whenever more operations are declared; 429 and 5xx are retried with backoff, other refusals logged once |
| `app.add_middleware(cst.ASGIMiddleware)` | FastAPI/Starlette: read `traceparent`/`baggage`, fingerprint the inbound credential, emit one `tool.report` per request |
| `@cst.operation(name, requires=[...], effect="updated", idempotent=False)` | Declare an operation: required scopes, default `EffectKind`, whether replays are safe. Feeds the manifest and names the operation on the report |
| `cst.decide(allowed, reason_code=None, missing_scopes=[])` | Record the tool's authorization decision for the current request |
| `cst.effect(kind, resource_ref, version_before, version_after, digest_of=record_dict)` | Record what changed. `digest_of` is hashed locally: `sha256` of canonical JSON (sorted keys, no whitespace, UTF-8). Only `digest_after` leaves the process |
| `cst.replayed()` | Mark the call as an idempotent replay (`idempotency.replayed`). The key is read from the `Idempotency-Key` header and sent keyed with the project salt, the same value the agent's `cs.step(idempotency_key=...)` sends |
| `with cst.invocation(headers, credential=None, operation=None) as call:` | Report one call without ASGI; set `call.status` to the response status. The middleware is built on it |

Only operations declared with `@cst.operation` are reported; other routes (health checks, static files) produce no report. A call refused before the handler body runs (an auth dependency, request validation) is still reported, named from the route Starlette matched. Once the response has started, its status stands: an error after that (the client disconnecting mid-body) does not turn a success into a failure. A call marked `cst.replayed()` without `cst.effect` reports effect `none`. Missing scopes honour `prefix:*` wildcards, as the server's rules do. The inbound credential is the `Authorization` header (the token after `Bearer`). Defaults when the developer calls nothing (Proposed): the middleware maps HTTP status to `decision`/`outcome`: 2xx → `allowed`/`succeeded`; 401 and 403 → `denied`/`denied`; 5xx or unhandled exception → `allowed`/`failed` (decision unknown, so `reason_code` is `unspecified`); other 4xx → `allowed`/`failed`. Explicit `cst.decide` and `cst.effect` calls override the defaults. Without `cst.effect`, a `succeeded` call reports the operation's declared effect kind with unknown resource and versions (the run shows "record state unknown"; with no resource it can never contradict a claim), and any other outcome reports `none`. A 401 or 403 with no `cst.decide` lists the operation's required scopes the token's JWT lacks as `missing_scopes` (`reason_code` `missing_scope`), when the token's scopes are known.

### 3.3 A2A adapter

`chainsight.adapters.a2a`, verified against `a2a-sdk` 1.4 (protobuf types; `chainsight[a2a]` pins `>=1.4,<2`). Tested with a real JSON-RPC server and client in one process.

| Piece | Behaviour |
|---|---|
| `Interceptor(agent=None, credential=None)` | A `ClientCallInterceptor`. `before(args)` on `send_message*`: calls `cs.hop(..., protocol="a2a")` (generating a `message_id` if the message has none), appends the extension URI to `message.extensions`, puts the envelope in `message.metadata[URI]`, and sets `A2A-Extensions` (merged) and `baggage` (other members kept) in a copy of the call context's `service_parameters`, which the transport sends as HTTP headers; `traceparent` is set only if none is there (an OpenTelemetry one is kept: the callee reads the envelope in the metadata first). The caller's context object is never changed. The outbound credential is the `Authorization` service parameter (set by `AuthInterceptor`, so list ours after it), else `credential=`; a token set as a default header on the shared httpx client is invisible to interceptors, so the SDK warns once. The callee's name is `agent=`, else its card's name normalised (`Billing Agent` → `billing-agent`). Outside a run the call goes ahead with no context |
| `wrap(executor)` | Runs `execute(context, event_queue)` inside `cs.serve`: envelope from `context.message.metadata`, else the headers in `context.call_context.state["headers"]`; credential from their `Authorization`; `context.task_id` and `context.context_id` recorded |
| Status mapping | The event queue is wrapped: each change of task state the executor publishes (on a `Task` or `TaskStatusUpdateEvent`) is a hop claim: `completed` → `completed`, `failed` and `rejected` → `failed`, `submitted` and `working` → `running`. A direct `Message` reply without a task claims `completed`. Claims name the hop being served, even when a step is open. A repeated state is not claimed again, and neither is a status the agent itself claimed last for this hop, nor `running` after any claim: the latest claim counts, so a bare one would erase the agent's `claimed_effects`. To report an unknown outcome, claim `indeterminate` yourself and end the task as input-required; canceled, input-required and auth-required make no claim. Claims follow a successful enqueue |
| `declare(card)` | Adds the extension to `capabilities.extensions` with `required: false` |
| `cs.instrument_a2a()` | Patches `ClientFactory.create` to append the interceptor (last, after any auth interceptor) and the request handlers (`DefaultRequestHandler`, which is `DefaultRequestHandlerV2` in 1.4, and `LegacyRequestHandler`) to wrap the executor and declare the extension on its card. Installs nothing when the SDK is disabled or not initialised |

A protobuf `Struct` turns the envelope's `v: 1` into `1.0`; the receiver accepts a number equal to 1 (never a boolean). The adapter's hooks are fail-open: if ChainSight fails, the A2A call proceeds unchanged.

Context storage rule: the wrapper sets contextvars before calling the inner executor, so `cs.step` and `cs.http_client` inside the executor find the hop.

## 4. Setup in two lines

Agents (with `chainsight[a2a]`):

```python
import chainsight as cs
cs.init(api_key=os.environ["CHAINSIGHT_API_KEY"], agent="billing-agent"); cs.instrument_a2a()
```

Tool:

```python
import chainsight.tool as cst
cst.init(api_key=os.environ["CHAINSIGHT_API_KEY"], tool="orders-db"); app.add_middleware(cst.ASGIMiddleware)
```

With `CHAINSIGHT_API_KEY` set, `cs.init(agent="billing-agent")` is enough (Proposed: `api_key` falls back to the env var). The agent key (`csk_agent_…`) and tool key (`csk_tool_…`) differ in role; a tool key is bound to one tool name, and `cst.init` fails open with a logged warning if the name does not match.

## 5. Full examples for the demo

These are shortened; the running code is in [`demo/`](../../demo/README.md). All processes use synthetic data. `exchange_token` is the demo mock token service client, i.e. the developer's own code. One difference matters in real agents: `cs.current_credential()` is `None` when the SDK is off, so the demo reads its bearer token from the request instead and works the same either way. A process that stops on SIGTERM under uvicorn should call `cs.shutdown()` (or `cst.shutdown()`) in its lifespan: uvicorn re-raises the signal, so `atexit` hooks do not run and the last second of events would be lost.

### 5.1 support-agent (root, agent A)

```python
import os, chainsight as cs
from a2a.client import ClientFactory  # verify import path against the pinned a2a-sdk

cs.init(agent="support-agent")
cs.instrument_a2a()

TOKEN = cs.credential(os.environ["OPERATOR_TOKEN"], kind="own")  # JWT: scopes decoded automatically

async def refund(order_id: int):
    with cs.start_run(principal="operator-1", alias="demo-operator",
                      entry_operation="orders.refund", label=f"Refund order {order_id}"):
        down = await exchange_token(TOKEN, audience="billing-agent",
                                    scopes=["orders:read", "orders:write"])
        # cs.exchange(exchange_token, TOKEN, ["orders:read","orders:write"]) records it in one call
        cs.record_exchange(TOKEN, ["orders:read", "orders:write"], down)
        client = ClientFactory.create(billing_card)          # interceptor is already installed
        result = await call_billing(client, down, order_id)  # hop.sent emitted by the interceptor
        cs.claim("completed" if result.ok else "failed", subject=("run", None))
        return result
```

### 5.2 billing-agent (agent B)

```python
cs.init(agent="billing-agent")
cs.instrument_a2a()

class BillingExecutor(AgentExecutor):            # wrapped automatically by instrument_a2a()
    async def execute(self, context, event_queue):
        inbound = cs.current_credential()        # fingerprinted on hop.received
        down = await cs.exchange(exchange_token, inbound,
                                 requested_scopes=["orders:read", "orders:write"])
        # S3 variant: pass `inbound` on unchanged -> classified `forwarded`
        await call_orders_agent(down, context)
```

### 5.3 orders-agent (agent C)

```python
cs.init(agent="orders-agent")
cs.instrument_a2a()

class OrdersExecutor(AgentExecutor):
    async def execute(self, context, event_queue):
        token = cs.current_credential()
        async with cs.http_client(headers={"Authorization": f"Bearer {token.value}"}) as http:
            with cs.step("orders-db", "orders.get", resource_ref="orders/42"):
                await http.get("http://orders-db/orders/42")
            with cs.step("orders-db", "orders.refund", resource_ref="orders/42",
                         idempotency_key=key) as s:
                for _ in range(3):
                    with s.attempt():                       # same step_id, attempt 1..3
                        r = await http.post("http://orders-db/orders/42/refund")
                        if r.status_code < 500: break
            cs.claim("completed", subject=("step", s.step_id),
                     claimed_effects=[{"tool": "orders-db", "operation": "orders.refund",
                                       "resource_ref": "orders/42"}])
```

`cs.claim` states what the agent believes. The SDK does not check it against the tool. In S1 the refund is denied and this agent still claims `completed`; ChainSight records both.

### 5.4 orders-db (tool)

```python
import chainsight.tool as cst
from fastapi import FastAPI, HTTPException

app = FastAPI()
cst.init(tool="orders-db")
app.add_middleware(cst.ASGIMiddleware)

@app.get("/orders/{oid}")
@cst.operation("orders.get", requires=["orders:read"], effect="none")
def get_order(oid: int): ...

@app.post("/orders/{oid}/refund")
@cst.operation("orders.refund", requires=["orders:write"], effect="updated", idempotent=False)
def refund(oid: int):
    order = DB[oid]
    granted = cst.inbound_scopes()                       # from the unverified-signature JWT the tool received
    if "orders:write" not in granted:
        cst.decide(False, reason_code="missing_scope", missing_scopes=["orders:write"])
        raise HTTPException(403, "missing scope")
    cst.decide(True)
    before = order["version"]
    order["status"], order["version"] = "refunded", before + 1
    cst.effect("updated", f"orders/{oid}", before, order["version"], digest_of=order)
    return {"ok": True}
```

The tool does its own authorization with its own validator; `cst.inbound_scopes()` is a convenience for the demo only (Proposed). It answers the same whether the SDK is enabled, disabled or not initialised, so turning ChainSight off never changes the tool's behaviour. When the SDK is off, a call keeps only its bearer token, and the scopes are decoded only if `inbound_scopes()` is called. Verifying tokens stays the tool's job.

## 6. Internals

### 6.1 Context storage

`contextvars.ContextVar` holds the current `Context` (envelope plus current `hop_id` and `step_id`). Contextvars follow `asyncio` tasks and `copy_context()`; plain threads need `contextvars.copy_context().run(...)`, and the docs say so. Missing context never raises: `current()` returns `None` and the caller records `context: missing` per [context-propagation §5](../architecture/context-propagation.md#5-when-context-is-missing).

### 6.2 IDs

| ID | Generation |
|---|---|
| `trace_id` | 16 random bytes (`secrets.token_bytes`), hex; all-zero rejected |
| `hop_id`, `step_id`, `invocation_id` | 8 random bytes, hex |
| `event_id` | UUIDv7 (own implementation for Python < 3.14; verify stdlib availability) |
| `seq` | per-emitter monotonic counter ([domain-model §7](../architecture/domain-model.md#7-invariants), invariant 8) |

### 6.3 Credential classification

Implements [context-propagation §6 and §7](../architecture/context-propagation.md#6-describing-a-credential). Per outbound call to another agent: compare `fp` with the inbound fingerprint of the current task; equal, and the receiver is not in the token's `aud` (or `aud` is unknown), means `forwarded`, while an inbound token presented to the party named in its audience is used as intended and is not forwarding. Then check whether it came from `exchange`/`record_exchange` or carries a JWT `act` claim (`exchanged`), then a `cs.credential(kind="own")` registration (`own`), else `unknown`. `shared` is derived on the server only. Tool calls (`cs.step`) skip the forwarding test: presenting the token an agent received at a tool is its normal use, and the server re-checks forwarding on hops only (F2), so a step reports the credential's own kind (S1: `exchanged`). JWT decoding is `base64url` plus `json`, no signature check, and only `scope`/`scp`, `aud`, `act`, `exp` survive; `sub` feeds `principal_ref` at the root and is then dropped. The credential string is hashed (SHA-256) when first seen and then dropped; events in the queue carry a placeholder that the exporter replaces with `HMAC-SHA256(salt, digest)` when it sends the batch ([context-propagation §6](../architecture/context-propagation.md#6-describing-a-credential)).

### 6.4 Exporter

| Setting | Value |
|---|---|
| Queue | In-memory, bounded at 10 000 events |
| Flush | Every 1 s or when 200 events are queued, from one daemon thread (or one task on the running loop for async-only apps; Proposed: thread by default) |
| Request | `POST /v1/events`, gzip body, at most 500 events and 512 KB ([diagrams §4](../architecture/diagrams.md#4-ingest-settlement-and-findings)) |
| Retry | Exponential backoff with full jitter on network errors, 429 and 5xx (honour `Retry-After`); base 0.5 s, cap 30 s, at most 6 attempts per batch (Proposed); no retry on 400 and 401. 403 on individual events is logged once per reason |
| Overflow | Drop oldest, increment a counter; the counter is sent as header `X-ChainSight-Dropped` on the next request and reset on 2xx |
| Shutdown | `atexit` flush with a 2 s ceiling (Proposed) |
| Lost batches | A batch that is refused (400, 401, 403, 413), still failing after the last retry, or an event over 16 KB, adds its events to the dropped counter, so the server records the loss as a telemetry gap |
| Delivery | At-least-once; ingest dedupes on `(project_id, event_id)` |

### 6.5 Fail-open guarantees

| Rule | Mechanism |
|---|---|
| Never raise into user code | Every public function and adapter hook is wrapped by a decorator that catches `Exception`, logs once per call site per minute to the `chainsight` logger, and returns a no-op result |
| Strict mode for tests | `CHAINSIGHT_STRICT=1` re-raises SDK-internal errors; off by default (Proposed) |
| User exceptions pass through | `with cs.step(...)` records the failure and re-raises the original exception object |
| No blocking I/O on the hot path | Hot path only appends to the queue; the config fetch and flushes run off-path |
| Timeouts | Connect 2 s, total 5 s per request (Proposed). If the config fetch (salt) fails, the SDK retries with backoff (capped at 60 s) and keeps events queued until the salt arrives: the server requires `fp`, so nothing is sent without one, and the bounded queue drops the oldest if the wait is long. It never sends an unkeyed hash |
| ChainSight down | Queue fills, oldest dropped, user code unaffected (chaos test, §10) |
| Disabled | `CHAINSIGHT_DISABLED=1` makes every call a no-op and installs no interceptors; the tool middleware still keeps the bearer token so `cst.inbound_scopes()` answers the same |

### 6.6 Privacy guards

| Guard | Detail |
|---|---|
| No payload capture | The SDK has no code path that reads request or response bodies, message parts, prompts, tool arguments or results |
| Allow-listed event builders | Events are built from typed dataclasses with a fixed field list; there is no `extra` or `**kwargs` passthrough. Server also rejects unknown fields ([domain-model §7](../architecture/domain-model.md#7-invariants), invariant 4) |
| Bounded free text | `label` capped at 80 and `alias` at 64 characters, control characters removed; `reason_code` must match `^[a-z0-9_]{1,64}$`; `resource_ref` capped at 128 characters and dropped when invalid (limits as the server enforces them, ingest-api §8) and documented as an identifier, never content |
| Credential handling | Hashed when first seen, then dropped; `repr` of a `cs.credential` handle is `Credential(<redacted>)`, never the value (the keyed `fp` is not known before the salt arrives) |
| Alias warning | `start_run(alias=...)` logs a warning if the value looks like an email |
| Digest only | `cst.effect` computes `sha256` locally; the record dict is not retained |

## 7. Performance budget

Target: **< 1 ms p95 added per instrumented call** on the hot path (proposal success measure; [overview quality goal 4](../architecture/overview.md#quality-goals-in-priority-order)). The hot path is ID generation, one HMAC (about the cost of hashing one token), one JWT decode (cached per credential fingerprint), building an event and a non-blocking queue append. No numbers are claimed until measured.

Benchmark (`sdk/python/bench/`, Proposed):

1. Local ASGI tool and a loopback agent client, fake ingest server running locally.
2. A: baseline N calls with ChainSight disabled; B: same with enabled. Same machine, warm-up discarded, at least 5 000 calls per arm.
3. Report p50/p95/p99 of the difference per call and of the SDK function timers themselves; a CI job fails when p95 overhead exceeds 1 ms on the CI runner (runner noise: compare against a recorded baseline, not an absolute).
4. Separate run with the fake ingest returning 503 to show the user path is unchanged.

## 8. Configuration

Explicit `init(...)` arguments win over environment variables.

| Variable | Default | Meaning |
|---|---|---|
| `CHAINSIGHT_API_KEY` | none | `csk_agent_…` or `csk_tool_…` |
| `CHAINSIGHT_INGEST_URL` | hosted URL (set at release) | Base URL of the API, e.g. `http://localhost:8000` |
| `CHAINSIGHT_DISABLED` | `0` | `1` turns the SDK into a no-op |
| `CHAINSIGHT_AGENT` / `CHAINSIGHT_TOOL` | none | Name when not passed to `init` |
| `CHAINSIGHT_FLUSH_INTERVAL_S` | `1` | Flush interval |
| `CHAINSIGHT_FLUSH_BATCH` | `200` | Events that trigger a flush |
| `CHAINSIGHT_QUEUE_MAX` | `10000` | Queue bound |
| `CHAINSIGHT_TIMEOUT_S` | `5` | Total request timeout |
| `CHAINSIGHT_LOG_LEVEL` | `WARNING` | Level of the `chainsight` logger |
| `CHAINSIGHT_STRICT` | `0` | Raise on misuse (tests only) |

## 9. Compatibility and versioning

| Topic | Policy |
|---|---|
| SDK version | Semantic versioning; pre-1.0 minor releases may change the API |
| Event `schema_version` | SDK sends the current version; ingest accepts current and previous ([overview §6](../architecture/overview.md#6-cross-cutting-concerns)) |
| Envelope `v` | `v: 1`; unknown fields ignored, a different major treated as missing context ([context-propagation §2](../architecture/context-propagation.md#2-the-envelope)) |
| Python | 3.11 or later; CI matrix 3.11, 3.12, 3.13 (Proposed) |
| `a2a-sdk` | `>=1.4,<2` in `chainsight[a2a]` (1.x uses protobuf types and `before`/`after` interceptors). CI tests the locked version; testing the range minimum too is open. The pre-1.0 `intercept(...)` API is not supported |
| `httpx`, Starlette | Minimum versions pinned; verify against the pinned versions |
| Rulesets | Server-side; SDK is unaffected by `ruleset_version` |

## 10. Testing

| Layer | What | Tooling |
|---|---|---|
| Unit | IDs, fingerprint vectors, JWT decode, classification table, canonical-JSON digest, exporter queue (overflow, backoff with a fake clock) | pytest |
| Fake ingest server | In-process ASGI app that records batches, can return 401/403/429/503, delays, and verifies gzip | pytest fixture |
| Contract | Every event the SDK can emit is validated against the JSON schema in [ingest-api.md](../api/ingest-api.md); a role-mismatch test (agent key posting `tool.report`) expects 403 | pytest + schema |
| Privacy | Canary secret: tokens, prompts and payload strings containing `CANARY-…` flow through the demo; assert no captured event or database row contains it | pytest |
| Adapter | A2A client and server in one process against the pinned `a2a-sdk`; check metadata, `A2A-Extensions` header, `task_id` capture, status mapping | pytest |
| Fail-open chaos | Ingest down, ingest slow, malformed config; user function output and exceptions identical to uninstrumented | pytest |
| Scenario | S1–S7 replayed through real SDKs, ingest and worker; stored findings equal the oracle ([findings-rules §7](../architecture/findings-rules.md#7-scenario-catalogue-and-test-oracle)) | CI |
| Benchmark | §7 | CI job |

## 11. LangGraph adapter outline (later)

| Concern | Approach (Proposed, unverified against the LangGraph version) |
|---|---|
| Scope | `chainsight[langgraph]`; same core, no change to events |
| Mapping | A graph invocation is a run (or a hop when nested); a node that calls a tool is a `step`; a node's final state status maps to `claim.reported` |
| Hooking | Callback handler or node wrapper that opens `cs.step` around tool calls; message and state contents are never read |
| Context | Envelope stored in contextvars; when subgraphs run in other processes, use the HTTP adapter headers |
| Open | Verify the callback API and state schema in the version chosen before committing |
