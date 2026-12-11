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
import { A, B, C, SCENARIOS, T, billingHistory, catalogHistory, fulfillmentHistory, inventoryHistory, sandboxHistory } from "./scenarios";

export const DEMO_PROJECT = "acme-support";

const BUILT: BuiltRun[] = SCENARIOS.map(buildRun);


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


const createdAt = "2026-11-28T11:58:00.000Z";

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
  ALL_RUNS.filter((r) => r.chain.includes(agent)).map((r) => r.started_at).sort().at(-1) ?? createdAt;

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

// Each project owns its traces. Never resolve a trace from another project's index.
const demoProjects = [
  { slug: DEMO_PROJECT, name: "Acme Support (demo)", runs: BUILT },
  { slug: "billing-operations", name: "Billing Operations", runs: billingHistory.map(buildRun) },
  { slug: "inventory-sync", name: "Inventory Sync", runs: inventoryHistory.map(buildRun) },
  { slug: "new-sandbox", name: "New Sandbox", runs: sandboxHistory.map(buildRun) },
  { slug: "order-fulfillment", name: "Order Fulfillment", runs: fulfillmentHistory.map(buildRun) },
  { slug: "product-catalog", name: "Product Catalog", runs: catalogHistory.map(buildRun) },
].map(({ slug, name, runs }) => ({
  summary: { slug, name, created_at: createdAt, runs_7d: runs.length, status_counts: statusCounts(runs.map(summaryOf)) },
  runs,
}));

const projectData = (slug: string) => demoProjects.find((p) => p.summary.slug === slug);
const projectTrace = (slug: string, id: string) => projectData(slug)?.runs.find((r) => r.detail.run.trace_id === id);

/** Fixture implementation of the data-access functions in lib/api/client.ts. */
export const mockApi = {
  async listProjects(): Promise<ProjectSummary[]> {
    return demoProjects.map((p) => p.summary);
  },
  async getProject(project: string): Promise<ProjectSummary | null> {
    return projectData(project)?.summary ?? null;
  },
  async listRuns(project: string, query: RunsQuery = {}): Promise<RunsPage | null> {
    const data = projectData(project);
    if (!data) return null;
    const runs = data.runs;
    const q = query.q?.trim().toLowerCase();
    const matching = runs.map((run) => ({
      ...summaryOf(run),
      finding_items: run.detail.findings.map(({ code, severity, title }) => ({ code, severity, title })),
    })).filter(
      (r) =>
        (!query.finding || r.finding_items.some((f) => f.code === query.finding)) &&
        (!query.agent || r.chain.includes(query.agent)) &&
        (!q || r.trace_id.startsWith(q) || (r.label ?? "").toLowerCase().includes(q)),
    );
    const items = matching.filter((r) => !query.status || r.status === query.status).sort(query.sort === "newest" ? (a, b) => b.started_at.localeCompare(a.started_at) : attentionOrder);
    // counts ignore the status filter so the filter tabs keep their totals
    return { items: items.slice(0, query.limit ?? 50), counts: statusCounts(matching), next_cursor: null };
  },
  async getRun(project: string, traceId: string): Promise<RunDetail | null> {
    return projectTrace(project, traceId)?.detail ?? null;
  },
  async getHop(project: string, traceId: string, hopId: string): Promise<HopDetail | null> {
    return projectTrace(project, traceId)?.hops.find((h) => h.hop_id === hopId) ?? null;
  },
  async getStep(project: string, traceId: string, stepId: string): Promise<StepDetail | null> {
    return projectTrace(project, traceId)?.steps.find((s) => s.step_id === stepId) ?? null;
  },
  async getPermissions(project: string, window: "7d" | "30d" = "7d"): Promise<PermissionsReport | null> {
    const data = projectData(project);
    if (!data) return null;
    const report = permissions(window);
    if (project === DEMO_PROJECT) return report;
    const steps = data.runs.flatMap((run) => run.steps);
    const agents: AgentPermissions[] = [...new Set(steps.map((s) => s.agent))].map((agent) => {
      const calls = steps.filter((s) => s.agent === agent);
      const granted = [...new Set(calls.flatMap((s) => s.agent_attempts.flatMap((a) => a.credential.scopes)))];
      const used = [...new Set(calls.filter((s) => s.invocations.some((i) => i.decision.result === "allowed"))
        .flatMap((s) => s.required_scopes))];
      return {
        agent, granted, used, requested_only: [], unused: granted.filter((scope) => !used.includes(scope)), suggested: used, sensitive_unused: [],
        credential_kinds: { exchanged: calls.reduce((n, s) => n + s.attempts, 0) },
        runs_observed: data.runs.filter((r) => r.detail.run.chain.includes(agent)).length,
        confidence: "low", last_seen: calls.map((s) => s.started_at).sort().at(-1)!, findings: [],
      };
    });
    return { ...report, scopes: [...new Set(agents.flatMap((a) => a.granted))], agents };
  },
  async getSetup(project: string): Promise<SetupStatus | null> {
    const data = projectData(project);
    if (!data) return null;
    if (project !== DEMO_PROJECT) {
      const steps = data.runs.flatMap((r) => r.steps);
      const agents = [...new Set(data.runs.flatMap((r) => r.detail.run.chain))];
      const tools = [...new Set(steps.map((s) => s.tool))];
      return {
        project: data.summary, keys: await mockApi.listKeys(project), ingest_url: "http://localhost:8000/v1",
        first_event_at: data.runs.map((r) => r.detail.run.started_at).sort()[0] ?? null,
        agents_seen: agents.map((name) => {
          const calls = steps.filter((s) => s.agent === name);
          const today = calls.filter((s) => s.started_at > "2026-12-05T10:30:00.000Z");
          const handoffs = data.runs.flatMap((r) => r.hops).flatMap((hop) => {
            if (hop.from_agent === name) return [hop.sent_at];
            return hop.to_agent === name && hop.received_at ? [hop.received_at] : [];
          });
          return { name, last_seen: [...handoffs, ...calls.map((s) => s.started_at)].sort().at(-1)!,
            events_24h: today.reduce((n, s) => n + 2 + s.attempts * 2, 0)
              + handoffs.filter((t) => t > "2026-12-05T10:30:00.000Z").length };
        }),
        tools_seen: tools.map((name) => {
          const calls = steps.filter((s) => s.tool === name);
          return { name, last_seen: calls.flatMap((s) => s.invocations.map((i) => i.received_at)).sort().at(-1)!,
            operations: [...new Set(calls.map((s) => s.operation))] };
        }),
        context_missing_calls: 0, unlinked_tool_reports: 0,
      };
    }
    return {
      project: data.summary,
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
    if (project === DEMO_PROJECT) return KEYS;
    const step = projectData(project)?.runs.flatMap((r) => r.steps).sort((a, b) => b.started_at.localeCompare(a.started_at))[0];
    if (!step) return [];
    return KEYS.slice(0, 2).map((key) => ({
      ...key, key_id: project + "-" + key.key_id, prefix: "csk_" + key.role + "_" + project.slice(0, 8),
      label: key.role === "tool" ? step.tool : step.agent, bound_name: key.role === "tool" ? step.tool : null,
      last_used_at: step.started_at,
    }));
  },
  async getSettings(project: string): Promise<ProjectSettings | null> {
    return projectData(project) ? SETTINGS : null;
  },
  traceIds(): string[] {
    return ALL_RUNS.map((r) => r.trace_id);
  },
};
