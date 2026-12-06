/**
 * Layout model for the run page's authority map (docs/ui/ui-spec.md section 4.3).
 *
 * Columns are the principal, each agent in chain order, then the tools. Each
 * scope is a horizontal lane. A lane runs between two columns when the scope
 * was passed along that hop; it ends with a tick where a hop dropped it, or a
 * red cut when a downstream step still needed it (an F1 finding). Stations
 * mark what each agent held: filled when a tool record shows the agent used
 * it, a dashed amber ring when F3 says it was never used. Tool columns are
 * solid cards: their rows are tool records, the evidence. A line reaches a
 * tool record from the agent that called the tool; when that agent is not the
 * last one in the chain, the line bends below the lane (a bypass) so it does
 * not read as passing through the later agents.
 *
 * Pure function of API data, computed on the server.
 */
import type {
  ChainNode,
  ClaimStatus,
  CredentialKind,
  RunDetail,
  StepDetail,
  StepOutcome,
  StepSummary,
  Verdict,
} from "@/lib/api/types";
import { isSensitive, unique } from "./scopes";

const GUTTER = 150; // lane labels
const COL = 176; // distance between columns
const FIRST_X = GUTTER + 46;
const LANE_TOP = 128;
const LANE_GAP = 34;
export const TOOL_W = 236;
const TOOL_GAP = 18;
export const TOOL_ICON_DX = 26;
export const TOOL_TEXT_DX = 44;
const END_DX = 32; // where a dropped lane stops after its station
export const BYPASS_DY = 13; // how far a bypass runs below its lane

// Which step a tool cell shows when several share one tool and scope: the worst.
const VERDICT_RANK: Record<Verdict, number> = { contradicted: 0, unverified: 1, indeterminate: 2, verified: 3 };
const OUTCOME_RANK: Record<StepOutcome, number> = { denied: 0, failed: 1, unknown: 2, succeeded: 3 };
const worse = (a: StepSummary, b: StepSummary) =>
  VERDICT_RANK[a.verdict] - VERDICT_RANK[b.verdict] || OUTCOME_RANK[a.outcome] - OUTCOME_RANK[b.outcome];

/** Lane labels share the gutter with the sensitive-scope lock. */
const labelFor = (scope: string, sensitive: boolean) => {
  const max = sensitive ? 15 : 18;
  return scope.length > max ? `${scope.slice(0, max - 1)}…` : scope;
};

export interface MapColumn {
  key: string;
  kind: ChainNode["kind"];
  name: string;
  x: number;
  claim: ClaimStatus | null;
  verdict: Verdict | null;
  credentialKinds: CredentialKind[];
  /** Principal: pseudonymous ref. */
  sub: string | null;
}
export interface MapLane {
  scope: string;
  /** The scope, shortened to fit the gutter. */
  label: string;
  y: number;
  sensitive: boolean;
}
export interface MapSegment {
  key: string;
  y: number;
  x1: number;
  x2: number;
  /** lane: normal; flag: forwarded or shared credential; ghost: needed but missing */
  tone: "lane" | "flag" | "ghost";
  dashed: boolean;
}
/** A call to a tool by an agent that is not the last in the chain: drawn below its lane. */
export interface MapBypass {
  key: string;
  y: number;
  x1: number;
  x2: number;
}
export interface MapStation {
  key: string;
  scope: string;
  agent: string;
  x: number;
  y: number;
  kind: "grant" | "held" | "used" | "excess";
}
export interface MapEnd {
  key: string;
  scope: string;
  x: number;
  y: number;
  needed: boolean;
}
export interface MapOrigin {
  key: string;
  scope: string;
  x: number;
  y: number;
}
/** One tool and scope. Shows the worst of its steps and links to it. */
export interface MapCell {
  key: string;
  stepId: string;
  scope: string;
  x: number;
  y: number;
  operation: string;
  resource: string | null;
  outcome: StepOutcome;
  verdict: Verdict;
  caller: string;
  /** Every agent with a step in this cell. */
  callers: string[];
  /** The shown step was called by the last agent, whose lanes reach the tool. */
  adjacent: boolean;
  duplicate: boolean;
  /** Other steps on the same tool and scope. */
  more: number;
}
export interface MapHop {
  hopId: string;
  from: string;
  to: string;
  x1: number;
  x2: number;
  kind: CredentialKind;
  removed: string[];
  added: string[];
  neededRemoved: string[];
  /** Ring colour: F1 on the hop, or F2 */
  tone: "bad" | "flag" | null;
  broken: boolean;
}
export interface MapTool {
  name: string;
  x: number;
  width: number;
}
export interface AuthorityMapModel {
  width: number;
  height: number;
  gutter: number;
  laneTop: number;
  laneBottom: number;
  columns: MapColumn[];
  lanes: MapLane[];
  segments: MapSegment[];
  bypasses: MapBypass[];
  stations: MapStation[];
  ends: MapEnd[];
  origins: MapOrigin[];
  cells: MapCell[];
  hops: MapHop[];
  tools: MapTool[];
}

export function buildAuthorityMap(
  detail: RunDetail,
  stepDetails: StepDetail[],
  sensitivePatterns: readonly string[],
): AuthorityMapModel {
  const { nodes, hops, findings, steps } = detail;
  const principal = nodes.find((n) => n.kind === "principal") ?? null;
  const agentNodes = nodes.filter((n) => n.kind === "agent");
  const agents = agentNodes.map((n) => n.name);
  const toolNodes = nodes.filter((n) => n.kind === "tool");
  const root = agents[0];
  const last = agents.at(-1);

  const hopFrom = (a: string) => hops.find((h) => h.from_agent === a);
  const hopTo = (a: string) => hops.find((h) => h.to_agent === a);
  // Scopes a tool saw on the agent's credential: the fallback when no hop says what it held.
  const seenByTools = (a: string) =>
    unique(stepDetails.filter((s) => s.agent === a).flatMap((s) => s.invocations.flatMap((i) => i.credential.scopes)));

  const held = new Map<string, string[]>();
  for (const a of agents) {
    const out = hopFrom(a);
    const inc = hopTo(a);
    if (out) held.set(a, out.held_scopes);
    else if (inc && inc.credential.kind !== "own" && inc.delegated_scopes.length) held.set(a, inc.delegated_scopes);
    else held.set(a, seenByTools(a));
  }
  const grant = root ? (held.get(root) ?? []) : [];

  // ── x positions ──
  const xOf = new Map<string, number>();
  let x = FIRST_X;
  if (principal) {
    xOf.set("principal", x);
    x += COL;
  }
  for (const a of agents) {
    xOf.set(a, x);
    x += COL;
  }
  const tools: MapTool[] = toolNodes.map((t, i) => ({ name: t.name, x: x - 40 + i * (TOOL_W + TOOL_GAP), width: TOOL_W }));
  const toolOf = new Map(tools.map((t) => [t.name, t]));
  const width = (tools.at(-1) ? tools.at(-1)!.x + TOOL_W : x) + 12;

  // ── lanes ──
  const scopes = unique([
    ...grant,
    ...agents.flatMap((a) => held.get(a) ?? []),
    ...hops.flatMap((h) => h.added_scopes),
    ...steps.flatMap((s) => s.required_scopes),
  ]);
  const lanes: MapLane[] = scopes.map((scope, i) => {
    const sensitive = isSensitive(scope, sensitivePatterns);
    return { scope, label: labelFor(scope, sensitive), y: LANE_TOP + i * LANE_GAP, sensitive };
  });
  const yOf = new Map(lanes.map((l) => [l.scope, l.y]));
  const laneBottom = LANE_TOP + Math.max(0, lanes.length - 1) * LANE_GAP;

  const segments: MapSegment[] = [];
  const bypasses: MapBypass[] = [];
  const stations: MapStation[] = [];
  const ends: MapEnd[] = [];
  const origins: MapOrigin[] = [];
  const segment = (y: number, x1: number, x2: number, tone: MapSegment["tone"] = "lane", dashed = false) =>
    segments.push({ key: `s${segments.length}`, y, x1, x2, tone, dashed });

  // ── tool cells (the tool's records, one per tool and required scope) ──
  const groups = new Map<string, { tool: MapTool; scope: string; steps: StepSummary[] }>();
  for (const st of steps) {
    const tool = toolOf.get(st.tool);
    if (!tool) continue;
    for (const scope of st.required_scopes) {
      const key = `${st.tool}|${scope}`;
      const group = groups.get(key) ?? { tool, scope, steps: [] };
      group.steps.push(st);
      groups.set(key, group);
    }
  }
  const cells: MapCell[] = [...groups].map(([key, g]) => {
    // A denial must not hide behind an earlier success on the same tool and scope.
    const shown = g.steps.reduce((w, s) => (worse(s, w) < 0 ? s : w));
    return {
      key,
      stepId: shown.step_id,
      scope: g.scope,
      x: g.tool.x,
      y: yOf.get(g.scope)!,
      operation: shown.operation,
      resource: shown.resource_ref,
      outcome: shown.outcome,
      verdict: shown.verdict,
      caller: shown.agent,
      callers: unique(g.steps.map((s) => s.agent)),
      adjacent: shown.agent === last,
      duplicate: shown.duplicate_effect,
      more: g.steps.length - 1,
    };
  });
  const cellOn = (scope: string) => cells.find((c) => c.scope === scope);

  // ── principal → root agent: the user's grant ──
  if (principal && root) {
    const px = xOf.get("principal")!;
    const ax = xOf.get(root)!;
    for (const s of grant) {
      const y = yOf.get(s)!;
      stations.push({ key: `p:${s}`, scope: s, agent: "principal", x: px, y, kind: "grant" });
      segment(y, px, ax);
    }
  }

  // ── hops ──
  const mapHops: MapHop[] = [];
  for (const h of hops) {
    const x1 = xOf.get(h.from_agent);
    const x2 = xOf.get(h.to_agent);
    if (x1 === undefined || x2 === undefined) continue;
    const broken = !h.received_at || h.context === "missing";
    const flag = h.credential.kind === "forwarded" || h.credential.kind === "shared";
    const hopFindings = findings.filter((f) => h.finding_ids.includes(f.finding_id));
    const needed = unique(hopFindings.filter((f) => f.code === "authority_lost").flatMap((f) => f.scopes));

    for (const s of h.delegated_scopes) {
      const y = yOf.get(s)!;
      if (h.added_scopes.includes(s)) {
        const mx = (x1 + x2) / 2;
        origins.push({ key: `${h.hop_id}:${s}`, scope: s, x: mx, y });
        segment(y, mx, x2, flag ? "flag" : "lane", broken);
      } else {
        segment(y, x1, x2, flag ? "flag" : "lane", broken);
      }
    }
    for (const s of h.removed_scopes) {
      const y = yOf.get(s);
      if (y === undefined) continue;
      const ex = x1 + END_DX;
      segment(y, x1, ex);
      const isNeeded = needed.includes(s);
      ends.push({ key: `${h.hop_id}:${s}`, scope: s, x: ex, y, needed: isNeeded });
      // Authority that should have arrived: a faint red trace to the tool record that missed it.
      const cell = isNeeded ? cellOn(s) : undefined;
      if (cell) segment(y, ex + 14, cell.x + TOOL_ICON_DX - 10, "ghost", true);
    }
    const codes = hopFindings.map((f) => f.code);
    mapHops.push({
      hopId: h.hop_id,
      from: h.from_agent,
      to: h.to_agent,
      x1: x1 + 18,
      x2: x2 - 18,
      kind: h.credential.kind,
      removed: h.removed_scopes,
      added: h.added_scopes,
      neededRemoved: h.removed_scopes.filter((s) => needed.includes(s)),
      tone: codes.includes("authority_lost")
        ? "bad"
        : codes.includes("credential_forwarded") || codes.includes("credential_shared")
          ? "flag"
          : null,
      broken,
    });
  }

  // ── agent stations ──
  const usedBy = (a: string, s: string) =>
    steps.some((st) => st.agent === a && st.required_scopes.includes(s) && st.outcome === "succeeded");
  const excessFor = (a: string, s: string) =>
    findings.some((f) => f.code === "excess_privilege" && f.agents.includes(a) && f.scopes.includes(s));
  for (const a of agents) {
    const ax = xOf.get(a)!;
    for (const s of held.get(a) ?? []) {
      stations.push({
        key: `${a}:${s}`,
        scope: s,
        agent: a,
        x: ax,
        y: yOf.get(s)!,
        kind: usedBy(a, s) ? "used" : excessFor(a, s) ? "excess" : "held",
      });
    }
  }

  // ── agents → tool records: each record is reached from the agent that called the tool ──
  const reached = new Set<string>(); // `${agent}|${scope}` already drawn to a record
  for (const c of cells) {
    for (const a of c.callers) {
      const ax = xOf.get(a);
      if (ax === undefined || !(held.get(a) ?? []).includes(c.scope)) continue;
      const to = c.x + TOOL_ICON_DX;
      if (a === last) segment(c.y, ax, to);
      else bypasses.push({ key: `b:${a}:${c.key}`, y: c.y, x1: ax, x2: to });
      reached.add(`${a}|${c.scope}`);
    }
  }
  // The rest of what the last agent held still reached the first tool on its credential.
  const firstTool = tools[0];
  if (last && firstTool) {
    const lx = xOf.get(last)!;
    const bypassed = new Set(bypasses.map((b) => b.y));
    for (const s of held.get(last) ?? []) {
      const y = yOf.get(s)!;
      // Stop at the card's edge where a bypass climbs into a record on the same lane.
      if (!reached.has(`${last}|${s}`)) segment(y, lx, firstTool.x + (bypassed.has(y) ? 2 : 12));
    }
  }

  const columns: MapColumn[] = [];
  if (principal) {
    columns.push({
      key: "principal",
      kind: "principal",
      name: principal.name,
      x: xOf.get("principal")!,
      claim: null,
      verdict: null,
      credentialKinds: [],
      sub: detail.run.principal?.ref ?? null,
    });
  }
  for (const n of agentNodes) {
    columns.push({
      key: n.name,
      kind: "agent",
      name: n.name,
      x: xOf.get(n.name)!,
      claim: n.claim,
      verdict: n.claim_verdict,
      credentialKinds: n.credential_kinds,
      sub: null,
    });
  }

  return {
    width,
    height: laneBottom + 92,
    gutter: GUTTER,
    laneTop: LANE_TOP,
    laneBottom,
    columns,
    lanes,
    segments,
    bypasses,
    stations,
    ends,
    origins,
    cells,
    hops: mapHops,
    tools,
  };
}
