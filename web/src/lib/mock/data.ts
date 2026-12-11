/**
 * In-memory implementation of the query API over the fixtures.
 * Behaves like the server: same filters, attention sort and shapes (types.ts).
 */
import type {
  AgentPermissions,
  ApiKey,
  FindingCode,
  HopDetail,
  PermissionsReport,
  ProjectSettings,
  ProjectSummary,
  RunDetail,
  RunsPage,
  RunsQuery,
  RunStatus,
  RunSummary,
  SetupStatus,
  StepDetail,
} from "@/lib/api/types";
import { buildRun, RULESET_VERSION, type BuiltRun } from "./build";
import { A, B, C, SCENARIOS, T } from "./scenarios";

export const DEMO_PROJECT = "acme-support";

const BUILT: BuiltRun[] = SCENARIOS.map(buildRun);
const BY_TRACE = new Map(BUILT.map((b) => [b.detail.run.trace_id, b]));

const summaryOf = (b: BuiltRun): RunSummary => {
  const { ruleset_version: _r, telemetry_gaps: _g, ...summary } = b.detail.run;
  return summary;
};
const ALL_RUNS: RunSummary[] = BUILT.map(summaryOf);

const STATUS_RANK: Record<RunStatus, number> = { failed: 0, unverified: 1, flagged: 2, running: 3, verified: 4 };
const severityRank = (r: RunSummary) => (r.findings.high ? 0 : r.findings.medium ? 1 : r.findings.low ? 2 : 3);

/** domain-model §5: failed → unverified → flagged → running → verified, then severity, then newest. */
export function attentionOrder(a: RunSummary, b: RunSummary): number {
  return (
    STATUS_RANK[a.status] - STATUS_RANK[b.status] ||
    severityRank(a) - severityRank(b) ||
    b.started_at.localeCompare(a.started_at)
  );
}

function statusCounts(runs: RunSummary[]): Record<RunStatus, number> {
  const counts: Record<RunStatus, number> = { running: 0, failed: 0, unverified: 0, flagged: 0, verified: 0 };
  for (const r of runs) counts[r.status] += 1;
  return counts;
}

const findingCodesOf = (traceId: string): FindingCode[] =>
  BY_TRACE.get(traceId)?.detail.findings.map((f) => f.code) ?? [];

const PROJECT: ProjectSummary = {
  slug: DEMO_PROJECT,
  name: "Acme Support (demo)",
  created_at: "2026-11-28T11:58:00.000Z",
  runs_7d: ALL_RUNS.length,
  status_counts: statusCounts(ALL_RUNS),
};

const KEYS: ApiKey[] = [
  {
    key_id: "key_01", role: "agent", bound_name: null, label: "Demo agents", prefix: "csk_agent_7Hq2b9Xa",
    created_at: "2026-11-28T12:04:00.000Z", last_used_at: "2026-12-06T10:21:31.000Z", revoked_at: null,
  },
  {
    key_id: "key_02", role: "tool", bound_name: T, label: "orders-db", prefix: "csk_tool_Xc81fQ2m",
    created_at: "2026-11-28T12:05:00.000Z", last_used_at: "2026-12-06T10:21:33.000Z", revoked_at: null,
  },
  {
    key_id: "key_03", role: "agent", bound_name: null, label: "First test key", prefix: "csk_agent_P0x7LmQe",
    created_at: "2026-11-28T12:00:00.000Z", last_used_at: "2026-11-29T16:40:00.000Z", revoked_at: "2026-11-30T09:12:00.000Z",
  },
];

const SETTINGS: ProjectSettings = {
  ruleset_version: RULESET_VERSION,
  retention_days: 14,
  settle_after_s: 10,
  sensitive_scope_patterns: ["hr:*", "customers:*", "payments:*", "*:admin", "admin:*", "*:delete"],
  identity_scopes: ["openid", "profile", "email", "offline_access"],
};

function agentFindings(agent: string): AgentPermissions["findings"] {
  const codes: FindingCode[] = ["excess_privilege", "credential_forwarded", "credential_shared"];
  return BUILT.flatMap((b) =>
    b.detail.findings
      .filter((f) => codes.includes(f.code) && f.agents.includes(agent))
      .map((f) => ({ finding_id: f.finding_id, trace_id: b.detail.run.trace_id, code: f.code, severity: f.severity, title: f.title })),
  );
}

const lastSeen = (agent: string) =>
  ALL_RUNS.filter((r) => r.chain.includes(agent)).map((r) => r.started_at).sort().at(-1) ?? PROJECT.created_at;

function permissions(window: "7d" | "30d"): PermissionsReport {
  const runs = window === "7d" ? 12 : 41;
  const scale = (n: number) => (window === "7d" ? n : Math.round(n * 3.4));
  return {
    window: { label: window, from: window === "7d" ? "2026-11-29T10:30:00.000Z" : "2026-11-06T10:30:00.000Z", to: "2026-12-06T10:30:00.000Z" },
    scopes: ["openid", "orders:read", "orders:write", "customers:read", "hr:read"],
    agents: [
      {
        agent: B,
        granted: ["orders:read", "orders:write", "customers:read", "hr:read"],
        used: ["orders:read"], // S7: billing-agent read orders/12 itself
        requested_only: ["orders:write"], // asked for in exchanges, exercised only by orders-agent
        unused: ["customers:read", "hr:read"],
        suggested: ["orders:read", "orders:write"],
        sensitive_unused: ["customers:read", "hr:read"],
        credential_kinds: { exchanged: scale(10), forwarded: 1, own: 1, shared: 1 },
        runs_observed: runs,
        confidence: "ok",
        last_seen: lastSeen(B),
        findings: agentFindings(B),
      },
      {
        agent: C,
        granted: ["openid", "orders:read", "orders:write", "customers:read", "hr:read"],
        used: ["orders:read", "orders:write"],
        requested_only: [],
        unused: ["customers:read", "hr:read"],
        suggested: ["orders:read", "orders:write"],
        sensitive_unused: ["customers:read", "hr:read"],
        credential_kinds: { exchanged: scale(17), forwarded: 2, shared: 1 },
        runs_observed: runs,
        confidence: "ok",
        last_seen: lastSeen(C),
        findings: agentFindings(C),
      },
    ],
    generated_at: "2026-12-06T10:30:00.000Z",
    ruleset_version: RULESET_VERSION,
  };
}

/** Fixture implementation of the data-access functions in lib/api/client.ts. */
export const mockApi = {
  async listProjects(): Promise<ProjectSummary[]> {
    return [PROJECT];
  },
  async getProject(project: string): Promise<ProjectSummary | null> {
    return project === DEMO_PROJECT ? PROJECT : null;
  },
  async listRuns(project: string, query: RunsQuery = {}): Promise<RunsPage | null> {
    // Like the API (404): an unknown project is not found, never an empty project. The runs page relies on this,
    // since it renders alongside the project layout and may finish first.
    if (project !== DEMO_PROJECT) return null;
    const q = query.q?.trim().toLowerCase();
    const items = ALL_RUNS.filter(
      (r) =>
        (!query.status || r.status === query.status) &&
        (!query.finding || findingCodesOf(r.trace_id).includes(query.finding)) &&
        (!query.agent || r.chain.includes(query.agent)) &&
        (!q || r.trace_id.startsWith(q) || (r.label ?? "").toLowerCase().includes(q)),
    ).sort(query.sort === "newest" ? (a, b) => b.started_at.localeCompare(a.started_at) : attentionOrder);
    // counts ignore the status filter so the filter tabs keep their totals
    return { items: items.slice(0, query.limit ?? 50), counts: statusCounts(ALL_RUNS), next_cursor: null };
  },
  async getRun(project: string, traceId: string): Promise<RunDetail | null> {
    return project === DEMO_PROJECT ? (BY_TRACE.get(traceId)?.detail ?? null) : null;
  },
  async getHop(project: string, traceId: string, hopId: string): Promise<HopDetail | null> {
    if (project !== DEMO_PROJECT) return null;
    return BY_TRACE.get(traceId)?.hops.find((h) => h.hop_id === hopId) ?? null;
  },
  async getStep(project: string, traceId: string, stepId: string): Promise<StepDetail | null> {
    if (project !== DEMO_PROJECT) return null;
    return BY_TRACE.get(traceId)?.steps.find((s) => s.step_id === stepId) ?? null;
  },
  async getPermissions(project: string, window: "7d" | "30d" = "7d"): Promise<PermissionsReport | null> {
    return project === DEMO_PROJECT ? permissions(window) : null;
  },
  async getSetup(project: string): Promise<SetupStatus | null> {
    if (project !== DEMO_PROJECT) return null;
    return {
      project: PROJECT,
      keys: KEYS,
      ingest_url: "http://localhost:8000/v1",
      first_event_at: "2026-12-06T09:05:12.000Z",
      agents_seen: [
        { name: A, last_seen: lastSeen(A), events_24h: 86 },
        { name: B, last_seen: lastSeen(B), events_24h: 97 },
        { name: C, last_seen: lastSeen(C), events_24h: 121 },
      ],
      tools_seen: [{ name: T, last_seen: "2026-12-06T10:21:33.000Z", operations: ["orders.get", "orders.refund"] }],
      context_missing_calls: 0,
      unlinked_tool_reports: 0,
    };
  },
  async listKeys(project: string): Promise<ApiKey[]> {
    return project === DEMO_PROJECT ? KEYS : [];
  },
  async getSettings(project: string): Promise<ProjectSettings | null> {
    return project === DEMO_PROJECT ? SETTINGS : null;
  },
  traceIds(): string[] {
    return ALL_RUNS.map((r) => r.trace_id);
  },
};
