/**
 * Data-access layer: one async function per query-API endpoint
 * (docs/api/query-api.md, docs/ui/ui-backend-integration.md). Server-side only.
 *
 * CHAINSIGHT_API_MODE=mock (default) serves the typed fixtures in lib/mock.
 * CHAINSIGHT_API_MODE=live calls `${CHAINSIGHT_API_URL}/api/v1/...` from the
 * Next.js server, forwarding the session cookie (ADR-0010). Live mode is the
 * Round 3 integration seam and has not been run against a real API yet.
 */
import { mockApi } from "@/lib/mock/data";
import type {
  ApiKey,
  HopDetail,
  PermissionsReport,
  Problem,
  ProjectSettings,
  ProjectSummary,
  RunDetail,
  RunsPage,
  RunsQuery,
  SetupStatus,
  StepDetail,
} from "./types";

export const API_MODE: "mock" | "live" = process.env.CHAINSIGHT_API_MODE === "live" ? "live" : "mock";

export class ApiError extends Error {
  constructor(
    readonly status: number,
    readonly problem: Problem | null,
  ) {
    super(problem?.title ?? `ChainSight API error ${status}`);
  }
}

async function live<T>(path: string): Promise<T | null> {
  // Read the request first: while prerendering at build time this defers the page to request time,
  // so a live-mode build needs no API URL (the Docker image gets it only at run time).
  const { cookies } = await import("next/headers");
  const session = (await cookies()).get("cs_session")?.value;
  const base = process.env.CHAINSIGHT_API_URL;
  if (!base) throw new Error("Set CHAINSIGHT_API_URL when CHAINSIGHT_API_MODE=live");
  if (!session) await signInFirst();
  const res = await fetch(`${base}/api/v1${path}`, {
    // Only the session cookie goes upstream, never the dashboard's other cookies.
    headers: { accept: "application/json", cookie: `cs_session=${session}` },
    cache: "no-store",
  });
  if (res.status === 401) await signInFirst(); // expired or signed out elsewhere
  if (res.status === 404) return null;
  if (!res.ok) throw new ApiError(res.status, (await res.json().catch(() => null)) as Problem | null);
  return (await res.json()) as T;
}

async function signInFirst(): Promise<never> {
  const { redirect } = await import("next/navigation");
  return redirect("/login");
}

function qs(params: Record<string, string | number | undefined>): string {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value !== undefined && value !== "") search.set(key, String(value));
  }
  const s = search.toString();
  return s ? `?${s}` : "";
}

const p = (project: string) => `/projects/${encodeURIComponent(project)}`;
// Ids come from the page URL: encode them so "..", "?" or "#" cannot reshape the upstream request.
const run = (project: string, traceId: string) => `${p(project)}/runs/${encodeURIComponent(traceId)}`;
const isLive = API_MODE === "live";

export const api = {
  listProjects: async (): Promise<ProjectSummary[]> =>
    isLive ? ((await live<ProjectSummary[]>("/projects")) ?? []) : mockApi.listProjects(),

  getProject: (project: string): Promise<ProjectSummary | null> =>
    isLive ? live(p(project)) : mockApi.getProject(project),

  listRuns: async (project: string, query: RunsQuery = {}): Promise<RunsPage | null> =>
    isLive ? live(`${p(project)}/runs${qs({ ...query })}`) : mockApi.listRuns(project, query),

  getRun: (project: string, traceId: string): Promise<RunDetail | null> =>
    isLive ? live(run(project, traceId)) : mockApi.getRun(project, traceId),

  getHop: (project: string, traceId: string, hopId: string): Promise<HopDetail | null> =>
    isLive ? live(`${run(project, traceId)}/hops/${encodeURIComponent(hopId)}`) : mockApi.getHop(project, traceId, hopId),

  getStep: (project: string, traceId: string, stepId: string): Promise<StepDetail | null> =>
    isLive ? live(`${run(project, traceId)}/steps/${encodeURIComponent(stepId)}`) : mockApi.getStep(project, traceId, stepId),

  getPermissions: (project: string, window: "7d" | "30d"): Promise<PermissionsReport | null> =>
    isLive ? live(`${p(project)}/permissions${qs({ window })}`) : mockApi.getPermissions(project, window),

  getSetup: (project: string): Promise<SetupStatus | null> =>
    isLive ? live(`${p(project)}/setup`) : mockApi.getSetup(project),

  listKeys: async (project: string): Promise<ApiKey[]> =>
    isLive ? ((await live<ApiKey[]>(`${p(project)}/keys`)) ?? []) : mockApi.listKeys(project),

  getSettings: (project: string): Promise<ProjectSettings | null> =>
    isLive ? live(`${p(project)}/settings`) : mockApi.getSettings(project),
};

/** Sample params for prerendering (generateStaticParams). Fixture ids in both modes. */
export const sampleParams = {
  projects: () => [{ project: "acme-support" }],
  traceIds: () => mockApi.traceIds().map((traceId) => ({ traceId })),
};
