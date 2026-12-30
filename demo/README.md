# ChainSight demo

> **Status:** Built (WS4-06 to WS4-11) · **Owner:** WS4

Three scripted A2A agents, a mock token service and a mock orders tool. They replay scenarios S1 to S7 of the [scenario catalogue](../docs/architecture/findings-rules.md#7-scenario-catalogue-and-test-oracle) through the real SDK, so ChainSight has real events to explain. There is no LLM: the same request always does the same thing. All data is synthetic.

```text
you ──HTTP──▶ support-agent ──A2A──▶ billing-agent ──A2A──▶ orders-agent ──HTTP──▶ orders-db
                    └──────── token exchange ────┴──▶ token-service
```

## Play it

With the Docker Compose stack ([deployment §2](../docs/architecture/deployment.md#2-docker-compose)):

1. Start the stack, sign in to the dashboard and create a project. On its Settings page create an agent key and a tool key bound to `orders-db`.
2. Put the keys in `deploy/.env` as `DEMO_AGENT_KEY` and `DEMO_TOOL_KEY`.
3. Start the demo and play:

```bash
docker compose -f deploy/docker-compose.yml --profile demo up -d --build --wait
docker compose -f deploy/docker-compose.yml run --rm demo-run        # S1 to S7
docker compose -f deploy/docker-compose.yml run --rm demo-run S1     # one of them
```

Without containers, against any running API (needs [uv](https://docs.astral.sh/uv/)):

```bash
cd demo
export CHAINSIGHT_INGEST_URL=http://localhost:8000 DEMO_AGENT_KEY=csk_agent_... DEMO_TOOL_KEY=csk_tool_...
uv run python -m chainsight_demo local        # starts all five processes, plays S1 to S7, stops them
```

Each run prints one JSON line with its `trace_id`. It settles about 10 seconds after its last event. Without keys the demo plays the same and nothing is recorded: the agents never depend on ChainSight.

## What each scenario does

The order number in the request picks the script ([scenarios.py](chainsight_demo/scenarios.py)).

| Scenario | Ask | What goes wrong | Where |
|---|---|---|---|
| S1 | Refund order 42 | The token service's policy drops `orders:write` for orders-agent. The refund gets a 403, and orders-agent never looks at the status | `tokens.py`, `orders_client.py` |
| S2 | Refund order 57 | Nothing | |
| S3 | Refund order 61 | billing-agent forwards its broad token instead of exchanging it | `agents.py` |
| S4 | Refund order 73 | The first refund commits but answers too late; the retry has no idempotency key | `orders.py`, `orders_client.py` |
| S5 | Refund order 80 | The refund is lost before it reaches the tool, so nobody knows | `orders.py` |
| S6 | Status of order 19 | orders-agent answers without calling the tool | `agents.py` |
| S7 | Refund order 12 | Two agents use one service-account key | `agents.py` |

A2A has no "outcome unknown" task state, so in S5 the agents end their tasks as `input-required` and claim `indeterminate` themselves.

## Test

```bash
uv run --with-editable ../server pytest       # under a minute; needs the PostgreSQL of server/README.md
```

[test_oracle.py](tests/test_oracle.py) starts the API, the worker and all five demo processes, plays the seven scenarios and checks:

- findings (code, severity, subject, scopes), step verdicts, run status and record versions **equal** the catalogue, with nothing extra;
- every finding cites a stored event;
- no token, user id, idempotency key or message text is in any database table or in the server log. A deliberately leaky string checks that the scan itself works.

[test_fail_open.py](tests/test_fail_open.py) plays the same scenarios with ChainSight off and with ingest unreachable: users get the same answers.

## Not for production

The token service authenticates nobody, and orders-db reads scopes from a token it does not verify (`cst.inbound_scopes()`). Neither is published outside the compose network.
