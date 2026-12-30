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
| Dashboard | Built in [`web/`](web/README.md): on synthetic sample data, or live against the API |
| Server | Built in [`server/`](server/README.md): ingest, worker, findings F1 to F5, query and admin API |
| Python SDK | Built in [`sdk/python/`](sdk/python/README.md): agent surface, tool surface, A2A adapter |
| Demo agents | Built in [`demo/`](demo/README.md): S1 to S7 through real A2A agents, checked against the expected findings in CI |
| Usability study, hosted live demo | Not done yet ([roadmap](docs/plan/roadmap.md#8-milestones)) |

## Repository layout

```
chainSight/
├── docs/            product, architecture, decisions (ADRs), plan, backend, api, sdk, ui
├── web/             Next.js dashboard (sample data or live)
├── server/          FastAPI API + worker
├── sdk/python/      chainsight package: agent + tool surfaces, A2A adapter
├── demo/            three A2A agents, token service, orders tool, scenarios S1-S7
└── deploy/          docker-compose.yml, env example
```

## Run the whole stack

Needs Docker. Follow [deployment §2](docs/architecture/deployment.md#2-docker-compose), then play the failing runs with the [demo agents](demo/README.md#play-it).

## Run the dashboard on sample data

Needs Node.js 20.9 or later.

```bash
cd web
npm install
npm run dev        # http://localhost:3000
```

Open the `acme-support` project. Good places to start: the failed run "Refund order 42" (scenario S1, authority lost at a handoff) and the Permissions page. Every run, key and agent is synthetic; the top bar says so.

## Documentation

Start with [docs/README.md](docs/README.md): it indexes the product, architecture, decision, API, backend, UI and plan documents. Contribution rules (branches, commits, reviews) are in [CONTRIBUTING.md](CONTRIBUTING.md).
