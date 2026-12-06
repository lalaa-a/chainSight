# ChainSight

Inter-agent workflow investigation system. When a multi-agent AI workflow fails, ChainSight shows who allowed each step, through which agent, and whether it really happened:

- **Authority:** what each agent held, what each handoff passed on or dropped, and which scope a denied call still needed.
- **Claims and evidence:** what each agent said it did, next to what the tool independently recorded.
- **Findings:** plain-sentence causes (authority lost at a handoff, token forwarded or shared, more access than needed, claim not trusted, duplicate or unknown effects) with a suggested fix.

ChainSight only observes and verifies; it never sits in the request path, and its SDKs fail open. It stores metadata and keyed fingerprints, never prompts, payloads or tokens.

Team zeroShot, SparkX '26. Round 1 proposal: [docs/Submission- 1-zeroShot.pdf](<docs/Submission- 1-zeroShot.pdf>).

## Status

| Part | State |
|---|---|
| Architecture, decisions, plan, API and UI specs | Written: [docs/](docs/README.md) |
| Dashboard prototype | Built in [`web/`](web/README.md), running on synthetic fixtures for scenarios S1 to S7 |
| Server, SDK, demo agents | Designed, not built yet (Round 3) |

## Repository layout

```
chainSight/
├── docs/            product, architecture, decisions (ADRs), plan, backend, api, sdk, ui
├── web/             Next.js dashboard prototype (mock mode on typed fixtures)
├── server/          FastAPI API + worker (Round 3, not yet created)
├── sdk/python/      chainsight package: agent + tool surfaces (Round 3, not yet created)
├── demo/            three A2A agents, token service, orders tool, scenarios S1-S7 (Round 3, not yet created)
└── deploy/          docker-compose.yml, env examples (Round 3, not yet created)
```

## Run the dashboard prototype

Needs Node.js 20.9 or later.

```bash
cd web
npm install
npm run dev        # http://localhost:3000
```

Open the `acme-support` project. Good places to start: the failed run "Refund order 42" (scenario S1, authority lost at a handoff) and the Permissions page. Every run, key and agent is synthetic; the top bar says so.

## Documentation

Start with [docs/README.md](docs/README.md): it indexes the product, architecture, decision, API, backend, UI and plan documents. Contribution rules (branches, commits, reviews) are in [CONTRIBUTING.md](CONTRIBUTING.md).
