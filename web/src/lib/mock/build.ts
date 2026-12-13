/**
 * Builds API-shaped fixtures from compact scenario definitions.
 *
 * Verdicts and run status are derived with the rules in
 * docs/architecture/domain-model.md §4–§5 so fixtures cannot drift from the
 * oracle. Findings are authored per scenario (findings-rules.md §7). In live
 * mode the server computes all of this; the UI never does.
 */
import type {
  AgentAttempt,
  ChainNode,
  Claim,
  ClaimedEffect,
  ClaimStatus,
  ContextPresence,
  CredentialKind,
  CredentialView,
  Decision,
  EffectKind,
  Finding,
  FindingCode,
  HopDetail,
  HopSummary,
  Invocation,
  Principal,
  RuleId,
  RunDetail,
  RunStatus,
  Severity,
  StepDetail,
  StepOutcome,
  StepSummary,
  ToolOutcome,
  Verdict,
} from "@/lib/api/types";
import { hex, uuid7 } from "./ids";

export const RULESET_VERSION = "1.0.0";

// ── Scenario definition types ───────────────────────────────────────────────

export interface CredDef {
  fp: string;
  kind: CredentialKind;
  scopes: string[];
  source?: CredentialView["scope_source"];
  aud?: string[];
  act?: string[];
}

export interface HopDef {
  from: string;
  to: string;
  at: number; // ms after run start
  held: string[];
  requested: string[];
  cred: CredDef; // outbound; its scopes are the delegated scopes
  exchange?: { requested: string[]; granted: string[]; subjectFp: string };
  claim: ClaimStatus | null;
  claimReason?: string;
  claimedEffects?: ClaimedEffect[];
  received?: boolean;
  context?: ContextPresence;
}

export interface InvDef {
  attempt: number;
  at: number;
  decision: Decision;
  reason?: string;
  missing?: string[];
  outcome: ToolOutcome;
  effect: EffectKind;
  vBefore: number | null;
  vAfter: number | null;
  replayed?: boolean;
}

export interface StepDef {
  agent: string;
  tool: string;
  operation: string;
  resource: string | null;
  required: string[];
  cred: CredDef;
  at: number;
  claim: ClaimStatus | null;
  claimReason?: string;
  attempts: { at: number; result: AgentAttempt["result"] }[];
  invocations: InvDef[];
}

export type SubjectRef =
  | { type: "hop"; hop: number }
  | { type: "step"; step: number }
  | { type: "agent"; agent: string }
  | { type: "run" };

export interface FindingDef {
  rule: RuleId;
  code: FindingCode;
  severity: Severity;
  subject: SubjectRef;
  scopes?: string[];
  agents?: string[];
  title: string;
  explanation: string;
  fix: string;
  evidence: string[]; // event keys such as "h1.sent", "s1.report", "s1.claim"
}

export interface ScenarioDef {
  key: string;
  label: string;
  entry: string;
  principal: Principal;
  startedAt: string;
  durationMs: number;
  settled: boolean;
  rootAgent: string;
  chain: string[];
  tools: string[];
  rootClaim: ClaimStatus | null;
  hops: HopDef[];
  steps: StepDef[];
  findings: FindingDef[];
  summary: string;
  /** Emitters that reported dropped events overlapping the run (domain-model §4 rule 9). */
  telemetryGaps?: { emitter: string; dropped: number }[];
}

export interface BuiltRun {
  detail: RunDetail;
  hops: HopDetail[];
  steps: StepDetail[];
}

// ── Domain rules used for fixtures (domain-model §4, §5) ───────────────────

const VERDICT_RANK: Record<Verdict, number> = {
  verified: 0,
  indeterminate: 1,
  unverified: 2,
  contradicted: 3,
};
export const SEVERITY_RANK: Record<Severity, number> = { high: 0, medium: 1, low: 2 };

export function stepOutcome(invocations: { outcome: ToolOutcome }[]): StepOutcome {
  if (invocations.length === 0) return "unknown";
  if (invocations.some((i) => i.outcome === "succeeded")) return "succeeded";
  return invocations[invocations.length - 1].outcome;
}

export function stepVerdict(claim: ClaimStatus | null, outcome: StepOutcome): Verdict {
  if (outcome === "unknown") {
    return claim === "completed" || claim === "failed" ? "unverified" : "indeterminate";
  }
  if (claim === "completed") return outcome === "succeeded" ? "verified" : "contradicted";
  if (claim === "failed") return outcome === "succeeded" ? "contradicted" : "verified";
  return "verified"; // indeterminate, running or no claim: the tool record resolves it
}

export function runStatus(
  settled: boolean,
  rootClaim: ClaimStatus | null,
  steps: StepSummary[],
  findings: Finding[],
): RunStatus {
  if (!settled) return "running";
  const verdicts = steps.map((s) => s.verdict);
  if (
    verdicts.includes("contradicted") ||
    steps.some((s) => s.outcome === "denied" || s.outcome === "failed") ||
    rootClaim === "failed"
  ) {
    return "failed";
  }
  if (
    verdicts.includes("unverified") ||
    verdicts.includes("indeterminate") ||
    findings.some((f) => f.code === "claim_unverified") ||
    (rootClaim === "completed" && steps.every((s) => s.outcome === "unknown"))
  ) {
    return "unverified";
  }
  return findings.length > 0 ? "flagged" : "verified";
}

const worst = (verdicts: Verdict[]): Verdict | null =>
  verdicts.length === 0
    ? null
    : verdicts.reduce((a, b) => (VERDICT_RANK[b] > VERDICT_RANK[a] ? b : a));

const minus = (a: string[], b: string[]) => a.filter((s) => !b.includes(s));

// ── Builder ────────────────────────────────────────────────────────────────

export function buildRun(def: ScenarioDef): BuiltRun {
  const startMs = Date.parse(def.startedAt);
  const iso = (offset: number) => new Date(startMs + offset).toISOString();
  const seed = `cs:${def.key}`;
  const traceId = hex(`${seed}:trace`, 32);
  const rootSpan = hex(`${seed}:root`, 16);
  const hopId = (i: number) => hex(`${seed}:hop:${i}`, 16);
  const stepId = (i: number) => hex(`${seed}:step:${i}`, 16);
  const eventId = (key: string) => uuid7(`${seed}:event:${key}`, startMs);

  const cred = (c: CredDef): CredentialView => ({
    fp: c.fp,
    kind: c.kind,
    scopes: c.scopes,
    scope_source: c.source ?? "jwt",
    aud: c.aud ?? [],
    act_chain: c.act ?? [],
    expires_at: (c.source ?? "jwt") === "jwt" ? iso(15 * 60_000) : null,
    salt_epoch: 1,
  });

  // Findings first: hops and steps list the ids that concern them.
  const resolveSubject = (s: SubjectRef): Finding["subject"] => {
    switch (s.type) {
      case "hop":
        return { type: "hop", id: hopId(s.hop) };
      case "step":
        return { type: "step", id: stepId(s.step) };
      case "agent":
        return { type: "agent", id: s.agent };
      default:
        return { type: "run", id: traceId };
    }
  };
  const findings: Finding[] = def.findings
    .map((f, order) => ({ f, order }))
    .sort((a, b) => SEVERITY_RANK[a.f.severity] - SEVERITY_RANK[b.f.severity] || a.order - b.order)
    .map(({ f }) => {
      const subject = resolveSubject(f.subject);
      return {
        finding_id: `fnd_${hex(`${f.rule}|${f.code}|${subject.type}|${subject.id}|${(f.scopes ?? []).join(" ")}`, 12)}`,
        rule: f.rule,
        code: f.code,
        severity: f.severity,
        subject,
        scopes: f.scopes ?? [],
        agents: f.agents ?? [],
        title: f.title,
        explanation: f.explanation,
        suggested_fix: f.fix,
        evidence_event_ids: f.evidence.map(eventId),
        ruleset_version: RULESET_VERSION,
      };
    });
  const findingIdsFor = (type: Finding["subject"]["type"], id: string) =>
    findings.filter((f) => f.subject.type === type && f.subject.id === id).map((f) => f.finding_id);

  // Steps
  const stepDetails: StepDetail[] = def.steps.map((s, i) => {
    const id = stepId(i);
    const enclosing = def.hops.findIndex((h) => h.to === s.agent);
    const invocations: Invocation[] = s.invocations.map((v, j) => ({
      invocation_id: hex(`${seed}:inv:${i}:${j}`, 16),
      attempt: v.attempt,
      received_at: iso(v.at),
      context: "present",
      credential: cred(s.cred),
      decision: {
        result: v.decision,
        reason_code: v.reason ?? null,
        required_scopes: s.required,
        missing_scopes: v.missing ?? [],
      },
      outcome: v.outcome,
      effect: {
        kind: v.effect,
        resource_ref: s.resource,
        version_before: v.vBefore,
        version_after: v.vAfter,
        digest_after: v.vAfter === null ? null : `sha256:${hex(`${s.resource}@v${v.vAfter}`, 64)}`,
      },
      idempotency: { key_hash: null, replayed: v.replayed ?? false },
      event_id: eventId(`s${i}.report.${j}`),
    }));
    const outcome = stepOutcome(invocations);
    const committed = invocations.filter(
      (v) => v.outcome === "succeeded" && v.effect.kind !== "none" && !v.idempotency.replayed,
    );
    const summary: StepSummary = {
      step_id: id,
      hop_id: enclosing >= 0 ? hopId(enclosing) : null,
      agent: s.agent,
      tool: s.tool,
      operation: s.operation,
      resource_ref: s.resource,
      required_scopes: s.required,
      attempts: s.attempts.length,
      claim: s.claim,
      outcome,
      effect: committed.length ? committed[committed.length - 1].effect.kind : "none",
      version_before: invocations.length ? invocations[0].effect.version_before : null,
      version_after: invocations.length ? invocations[invocations.length - 1].effect.version_after : null,
      verdict: stepVerdict(s.claim, outcome),
      duplicate_effect: committed.length >= 2,
      started_at: iso(s.at),
      finding_ids: findingIdsFor("step", id),
    };
    const claims: Claim[] = s.claim
      ? [
          {
            subject: "step",
            subject_id: id,
            agent: s.agent,
            status: s.claim,
            reason_code: s.claimReason ?? null,
            claimed_effects: [],
            reported_at: iso((s.attempts.at(-1)?.at ?? s.at) + 400),
            event_id: eventId(`s${i}.claim`),
          },
        ]
      : [];
    return {
      ...summary,
      claims,
      agent_attempts: s.attempts.map((a, j) => ({
        attempt: j + 1,
        started_at: iso(a.at),
        credential: cred(s.cred),
        result: a.result,
      })),
      invocations,
      explanation: explain(s, outcome, committed),
    };
  });
  const steps: StepSummary[] = stepDetails.map(stripStepDetail);

  // Claim roll-up: worst verdict at or below an agent (domain-model §4).
  const indexOf = (agent: string) => def.chain.indexOf(agent);
  const rollup = (agentIndex: number): Verdict | null => {
    const below = def.chain.slice(agentIndex);
    const verdicts = steps.filter((s) => below.includes(s.agent)).map((s) => s.verdict);
    for (const f of findings) {
      if (f.code !== "claim_unverified" || f.subject.type !== "hop") continue;
      const hopIndex = def.hops.findIndex((_, i) => hopId(i) === f.subject.id);
      if (hopIndex >= 0 && below.includes(def.hops[hopIndex].to)) verdicts.push("unverified");
    }
    return worst(verdicts);
  };

  // Hops
  const hopDetails: HopDetail[] = def.hops.map((h, i) => {
    const id = hopId(i);
    const delegated = h.cred.scopes;
    const removed = minus(h.held, delegated);
    const added = minus(delegated, h.held);
    const sentAt = iso(h.at);
    const below = def.chain.slice(indexOf(h.to));
    const summary: HopSummary = {
      hop_id: id,
      parent_span_id: i === 0 ? rootSpan : hopId(i - 1),
      from_agent: h.from,
      to_agent: h.to,
      chain: def.chain.slice(0, indexOf(h.from) + 1),
      sent_at: sentAt,
      received_at: h.received === false ? null : iso(h.at + 38),
      held_scopes: h.held,
      requested_scopes: h.requested,
      delegated_scopes: delegated,
      removed_scopes: removed,
      added_scopes: added,
      credential: cred(h.cred),
      context: h.context ?? "present",
      authority_changed:
        removed.length > 0 || added.length > 0 || h.cred.kind === "forwarded" || h.cred.kind === "shared",
      claim: h.claim,
      claim_verdict: rollup(indexOf(h.to)),
      finding_ids: findingIdsFor("hop", id),
    };
    return {
      ...summary,
      inbound_credential: h.received === false ? null : cred(h.cred),
      exchange: h.exchange
        ? {
            method: "rfc8693",
            requested_scopes: h.exchange.requested,
            granted_scopes: h.exchange.granted,
            subject_fp: h.exchange.subjectFp,
            result_fp: h.cred.fp,
            at: iso(h.at - 31),
          }
        : null,
      a2a: {
        task_id: h.received === false ? null : `task_${hex(`${seed}:task:${i}`, 12)}`,
        context_id: `ctx_${hex(`${seed}:ctx`, 12)}`,
        message_id: `msg_${hex(`${seed}:msg:${i}`, 12)}`,
      },
      downstream: stepDetails
        .filter((s) => below.includes(s.agent))
        .map((s) => {
          const last = s.invocations.at(-1);
          return {
            step_id: s.step_id,
            tool: s.tool,
            operation: s.operation,
            required_scopes: s.required_scopes,
            decision: last ? last.decision.result : null,
            missing_scopes: last ? last.decision.missing_scopes : [],
          };
        }),
      claimed_effects: h.claimedEffects ?? [],
    };
  });
  const hops: HopSummary[] = hopDetails.map(stripHopDetail);

  // Run
  const status = runStatus(def.settled, def.rootClaim, steps, findings);
  const top = findings[0] ?? null;
  const flaggedHop = (() => {
    for (const h of hops) {
      if (h.received_at === null) return { from_agent: h.from_agent, to_agent: h.to_agent, reason: "chain_broken" as const };
      const f = findings.find(
        (x) => x.subject.type === "hop" && x.subject.id === h.hop_id &&
          (x.code === "authority_lost" || x.code === "credential_forwarded"),
      );
      if (f) return { from_agent: h.from_agent, to_agent: h.to_agent, reason: f.code as "authority_lost" | "credential_forwarded" };
    }
    return null;
  })();
  const count = (v: Verdict) => steps.filter((s) => s.verdict === v).length;
  const severityCount = (s: Severity) => findings.filter((f) => f.severity === s).length;

  const nodes: ChainNode[] = [
    { id: "principal", kind: "principal", name: def.principal.alias ?? def.principal.ref, claim: null, claim_verdict: null, credential_kinds: [] },
    ...def.chain.map((agent, i): ChainNode => {
      const kinds = new Set<CredentialKind>([
        ...hops.filter((h) => h.from_agent === agent).map((h) => h.credential.kind),
        ...stepDetails.filter((s) => s.agent === agent).flatMap((s) => s.agent_attempts.slice(0, 1).map((a) => a.credential.kind)),
      ]);
      return {
        id: agent,
        kind: "agent",
        name: agent,
        claim: i === 0 ? def.rootClaim : (def.hops.find((h) => h.to === agent)?.claim ?? null),
        claim_verdict: rollup(i),
        credential_kinds: [...kinds],
      };
    }),
    ...def.tools.map((tool): ChainNode => ({ id: tool, kind: "tool", name: tool, claim: null, claim_verdict: null, credential_kinds: [] })),
  ];

  const endOffset = def.durationMs;
  const claims: Claim[] = [
    ...(def.rootClaim
      ? [{
          subject: "run" as const,
          subject_id: traceId,
          agent: def.rootAgent,
          status: def.rootClaim,
          reason_code: null,
          claimed_effects: [],
          reported_at: iso(endOffset),
          event_id: eventId("run.claim"),
        }]
      : []),
    ...def.hops.flatMap((h, i) =>
      h.claim
        ? [{
            subject: "hop" as const,
            subject_id: hopId(i),
            agent: h.to,
            status: h.claim,
            reason_code: h.claimReason ?? null,
            claimed_effects: h.claimedEffects ?? [],
            reported_at: iso(endOffset - 120 * (i + 1)),
            event_id: eventId(`h${i}.claim`),
          }]
        : [],
    ),
  ];

  const detail: RunDetail = {
    run: {
      trace_id: traceId,
      label: def.label,
      entry_operation: def.entry,
      principal: def.principal,
      root_agent: def.rootAgent,
      chain: def.chain,
      tools: def.tools,
      status,
      root_claim: def.rootClaim,
      steps: {
        total: steps.length,
        verified: count("verified"),
        contradicted: count("contradicted"),
        unverified: count("unverified"),
        indeterminate: count("indeterminate"),
      },
      findings: { high: severityCount("high"), medium: severityCount("medium"), low: severityCount("low") },
      top_finding: top ? { code: top.code, severity: top.severity, title: top.title } : null,
      flagged_hop: flaggedHop,
      started_at: def.startedAt,
      ended_at: def.settled ? iso(endOffset) : null,
      duration_ms: def.settled ? endOffset : null,
      settled: def.settled,
      orphan: false,
      ruleset_version: RULESET_VERSION,
      telemetry_gaps: def.telemetryGaps ?? [],
    },
    summary: def.summary,
    nodes,
    hops,
    steps,
    findings,
    claims,
  };
  return { detail, hops: hopDetails, steps: stepDetails };
}

function stripStepDetail(s: StepDetail): StepSummary {
  const { claims: _c, agent_attempts: _a, invocations: _i, explanation: _e, ...summary } = s;
  return summary;
}

function stripHopDetail(h: HopDetail): HopSummary {
  const { inbound_credential: _i, exchange: _e, a2a: _a, downstream: _d, claimed_effects: _c, ...summary } = h;
  return summary;
}

/** "Claimed done, verified denied, record unchanged." — the proposal's own phrasing. */
function explain(s: StepDef, outcome: StepOutcome, committed: Invocation[]): string {
  const claim =
    s.claim === "completed" ? "Claimed done"
    : s.claim === "failed" ? "Claimed failed"
    : s.claim === "indeterminate" ? `Agent unsure${s.claimReason ? ` (${s.claimReason})` : ""}`
    : s.claim === "running" ? "Still running"
    : "No claim";
  const tool =
    outcome === "succeeded" ? "verified done"
    : outcome === "denied" ? "verified denied"
    : outcome === "failed" ? "verified failed"
    : "no tool record";
  let record: string;
  if (outcome === "unknown") record = "record state unknown";
  else if (committed.length === 0) record = "record unchanged";
  else {
    const first = committed[0].effect;
    const last = committed[committed.length - 1].effect;
    const times = committed.length === 1 ? "" : committed.length === 2 ? " twice" : ` ${committed.length} times`;
    record = `record changed${times} (v${first.version_before} → v${last.version_after})`;
  }
  return `${claim}, ${tool}, ${record}.`;
}
