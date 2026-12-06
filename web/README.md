# ChainSight dashboard (prototype)

The Round 2 dashboard prototype: the screens a developer uses to investigate a multi-agent run. It runs on typed, synthetic fixtures for scenarios S1 to S7 and has no backend yet. The screens are specified in [docs/ui/ui-spec.md](../docs/ui/ui-spec.md) and the data layer in [docs/ui/ui-backend-integration.md](../docs/ui/ui-backend-integration.md).

## Run

Needs Node.js 20.9 or later.

```bash
npm install
npm run dev                      # development server, http://localhost:3000
npm run build && npm run start   # production build
npm run lint                     # ESLint
```

## Screens

| Route | Screen |
|---|---|
| `/` | Projects |
| `/p/[project]/runs` | Runs list: status tabs, search, finding filter, order; running runs pinned above |
| `/p/[project]/runs/[traceId]` | Run page: summary, authority map, steps, findings. `?hop=<id>` opens the hop drawer, `?step=<id>` the verification drawer |
| `/p/[project]/agents` | Permissions report: granted versus used per agent, suggested narrower grants |
| `/p/[project]/setup` | Setup: keys, snippets, checks that events arrive |
| `/p/[project]/settings` | Keys and project settings (read-only in the prototype) |

## Data modes

| `CHAINSIGHT_API_MODE` | Source |
|---|---|
| `mock` (default) | Fixtures in `src/lib/mock`, built from the scenario definitions in `scenarios.ts` |
| `live` | `${CHAINSIGHT_API_URL}/api/v1/...`, forwarding the session cookie. Written against the query API contract but **not run yet**: the API does not exist |

`src/lib/api/types.ts` is the canonical response contract; [docs/api/query-api.md](../docs/api/query-api.md) is written from it.

## Layout

| Path | Contents |
|---|---|
| `src/app` | Routes (App Router), layouts, `error.tsx` and `not-found.tsx` |
| `src/components` | UI by screen (`runs/`, `run/`, `permissions/`, `setup/`, `shell/`) plus shared marks and page primitives |
| `src/lib/api` | `types.ts` (contract) and `client.ts` (data layer, mock or live) |
| `src/lib/mock` | Fixture builder and scenarios |
| `src/lib/authority-map.ts` | Pure layout model for the run page's authority map |

## Notes for contributors

- Next.js 16.5 with `cacheComponents` and `partialPrefetching` on, React 19, Tailwind CSS 4. APIs differ from older Next.js versions: read the guides in `node_modules/next/dist/docs/` before changing routing or data fetching (see `AGENTS.md`).
- Pages read `params` and `searchParams` inside `<Suspense>`; filters are URL state and are applied on the server.
- Drawers are native modal `<dialog>` elements driven by `?hop` / `?step` through `history.pushState`.
- Every status is shown with colour, an icon and words; claims are drawn hollow, tool records solid. Check changes in both colour schemes and at 390 px width.
