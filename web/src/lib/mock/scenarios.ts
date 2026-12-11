/**
 * Fixture scenarios. S1–S7 follow docs/architecture/findings-rules.md §7 exactly;
 * R-runs are clean filler runs; L1 is a run still in progress. All data is synthetic.
 */
import type { Principal } from "@/lib/api/types";
import type { CredDef, HopDef, ScenarioDef, StepDef } from "./build";
import { fingerprint as fp } from "./ids";

export const A = "support-agent";
export const B = "billing-agent";
export const C = "orders-agent";
export const T = "orders-db";
const CHAIN = [A, B, C];

const operator: Principal = { ref: "u_7f3a9c21d0e4", alias: "demo-operator" };
const supervisor: Principal = { ref: "u_2c81e0f4a9b7", alias: "demo-supervisor" };

const USER = ["openid", "orders:read", "orders:write", "customers:read"];
const SUPERVISOR = [...USER, "hr:read"];
const RW = ["orders:read", "orders:write"];
const R = ["orders:read"];
const SVC = ["orders:read", "orders:write", "customers:read"];

// ── Building blocks ────────────────────────────────────────────────────────

function hopAB(k: string, scopes = RW, at = 120): HopDef {
  return {
    from: A, to: B, at, held: USER, requested: scopes,
    cred: { fp: fp(`${k}:T1`), kind: "exchanged", scopes, aud: [B], act: [A] },
    exchange: { requested: scopes, granted: scopes, subjectFp: fp(`${k}:T0`) },
    claim: "completed",
  };
}

function hopBC(k: string, effect: { operation: string; order: number }, granted = RW, at = 940): HopDef {
  return {
    from: B, to: C, at, held: RW, requested: RW,
    cred: { fp: fp(`${k}:T2`), kind: "exchanged", scopes: granted, aud: [C, T], act: [A, B] },
    exchange: { requested: RW, granted, subjectFp: fp(`${k}:T1`) },
    claim: "completed",
    claimedEffects: [{ tool: T, operation: effect.operation, resource_ref: `orders/${effect.order}` }],
  };
}

const t2 = (k: string, scopes = RW): CredDef => ({ fp: fp(`${k}:T2`), kind: "exchanged", scopes, aud: [C, T], act: [A, B] });

function getStep(order: number, v: number, cred: CredDef, at = 1710, agent = C): StepDef {
  return {
    agent, tool: T, operation: "orders.get", resource: `orders/${order}`, required: ["orders:read"], cred, at,
    claim: "completed",
    attempts: [{ at, result: "response" }],
    invocations: [{ attempt: 1, at: at + 19, decision: "allowed", outcome: "succeeded", effect: "none", vBefore: v, vAfter: v }],
  };
}

function refundStep(order: number, v: number, cred: CredDef, at = 2580, agent = C): StepDef {
  return {
    agent, tool: T, operation: "orders.refund", resource: `orders/${order}`, required: ["orders:write"], cred, at,
    claim: "completed",
    attempts: [{ at, result: "response" }],
    invocations: [{ attempt: 1, at: at + 24, decision: "allowed", outcome: "succeeded", effect: "updated", vBefore: v, vAfter: v + 1 }],
  };
}

function cleanRefund(key: string, order: number, startedAt: string, v: number, principal = operator): ScenarioDef {
  return {
    key, label: `Refund order ${order}`, entry: "refund_order", principal, startedAt, durationMs: 3640, settled: true,
    rootAgent: A, chain: CHAIN, tools: [T], rootClaim: "completed",
    hops: [hopAB(key), hopBC(key, { operation: "orders.refund", order })],
    steps: [getStep(order, v, t2(key)), refundStep(order, v, t2(key))],
    findings: [],
    summary: `Every step is backed by orders-db: the refund on orders/${order} committed (version ${v} → ${v + 1}) under authority delegated from ${principal.alias}.`,
  };
}

function cleanStatus(key: string, order: number, startedAt: string, v: number): ScenarioDef {
  return {
    key, label: `Status of order ${order}`, entry: "order_status", principal: operator, startedAt, durationMs: 2210, settled: true,
    rootAgent: A, chain: CHAIN, tools: [T], rootClaim: "completed",
    hops: [hopAB(key, R), { ...hopBC(key, { operation: "orders.get", order }, R), held: R, requested: R, exchange: { requested: R, granted: R, subjectFp: fp(`${key}:T1`) } }],
    steps: [getStep(order, v, t2(key, R))],
    findings: [],
    summary: `orders-db confirms the read of orders/${order} that orders-agent reported.`,
  };
}

// ── S1–S7 ──────────────────────────────────────────────────────────────────

const S1: ScenarioDef = {
  key: "S1", label: "Refund order 42", entry: "refund_order", principal: operator,
  startedAt: "2026-12-06T09:12:04.000Z", durationMs: 4180, settled: true,
  rootAgent: A, chain: CHAIN, tools: [T], rootClaim: "completed",
  hops: [hopAB("S1"), hopBC("S1", { operation: "orders.refund", order: 42 }, ["openid", "orders:read"])],
  steps: [
    getStep(42, 7, t2("S1", ["openid", "orders:read"])),
    {
      ...refundStep(42, 7, t2("S1", ["openid", "orders:read"])),
      invocations: [{ attempt: 1, at: 2603, decision: "denied", reason: "missing_scope", missing: ["orders:write"], outcome: "denied", effect: "none", vBefore: 7, vAfter: 7 }],
    },
  ],
  findings: [
    {
      rule: "F1", code: "authority_lost", severity: "high", subject: { type: "hop", hop: 1 },
      scopes: ["orders:write"], agents: [B, C],
      title: "orders:write was removed at billing-agent → orders-agent",
      explanation: "billing-agent held orders:write, but the credential it passed to orders-agent did not include it: the token exchange requested orders:read orders:write and was granted openid orders:read. orders-agent then called orders.refund, which needs orders:write, and orders-db denied it.",
      fix: "Check the token-exchange policy for audience orders-agent: it must grant orders:write when billing-agent asks for it.",
      evidence: ["h1.exchange", "h1.sent", "s1.report.0"],
    },
    {
      rule: "F4", code: "claim_contradicted", severity: "high", subject: { type: "step", step: 1 },
      agents: [C],
      title: "orders-agent said the refund was done; orders-db denied it",
      explanation: "orders-agent claimed completed. orders-db received the call with scopes openid orders:read, denied it for missing orders:write, and orders/42 stayed at version 7. billing-agent and support-agent relayed the claim, so the user was told the refund was issued.",
      fix: "Have orders-agent report the tool's decision instead of the model's summary, and treat a denied tool call as a failed task.",
      evidence: ["s1.claim", "s1.report.0"],
    },
  ],
  summary: "orders:write was removed at billing-agent → orders-agent, so orders-db denied the refund. orders-agent still said it was done, and the user was told so.",
};

const S2 = cleanRefund("S2", 57, "2026-12-06T09:20:31.000Z", 3);

const S3_T1 = fp("S3:T1");
const S3_SCOPES = ["orders:read", "orders:write", "customers:read", "hr:read"];
const S3: ScenarioDef = {
  key: "S3", label: "Refund order 61", entry: "refund_order", principal: supervisor,
  startedAt: "2026-12-06T09:31:10.000Z", durationMs: 3920, settled: true,
  rootAgent: A, chain: CHAIN, tools: [T], rootClaim: "completed",
  hops: [
    {
      from: A, to: B, at: 120, held: SUPERVISOR, requested: S3_SCOPES,
      cred: { fp: S3_T1, kind: "exchanged", scopes: S3_SCOPES, aud: [B], act: [A] },
      exchange: { requested: S3_SCOPES, granted: S3_SCOPES, subjectFp: fp("S3:T0") },
      claim: "completed",
    },
    {
      from: B, to: C, at: 910, held: S3_SCOPES, requested: [],
      cred: { fp: S3_T1, kind: "forwarded", scopes: S3_SCOPES, aud: [B], act: [A] },
      claim: "completed",
      claimedEffects: [{ tool: T, operation: "orders.refund", resource_ref: "orders/61" }],
    },
  ],
  steps: [
    getStep(61, 1, { fp: S3_T1, kind: "forwarded", scopes: S3_SCOPES, aud: [B], act: [A] }),
    refundStep(61, 1, { fp: S3_T1, kind: "forwarded", scopes: S3_SCOPES, aud: [B], act: [A] }),
  ],
  findings: [
    {
      rule: "F2", code: "credential_forwarded", severity: "high", subject: { type: "hop", hop: 1 },
      agents: [B, C],
      title: "billing-agent and orders-agent used the same credential",
      explanation: `billing-agent passed its inbound token (${S3_T1}) to orders-agent unchanged. The token was issued for billing-agent, not orders-agent, and carries orders:read orders:write customers:read hr:read, so orders-agent can do everything billing-agent can.`,
      fix: "Exchange the token for one scoped to orders-agent's task (RFC 8693) instead of forwarding it. MCP security guidance forbids token passthrough.",
      evidence: ["h1.sent", "h1.received", "h0.received"],
    },
    {
      rule: "F3", code: "excess_privilege", severity: "medium", subject: { type: "agent", agent: B },
      scopes: ["customers:read", "hr:read"], agents: [B],
      title: "billing-agent holds customers:read and hr:read and has never used them",
      explanation: "support-agent's token exchange requested these scopes for billing-agent, but no step in this run needed them. Both are sensitive scopes.",
      fix: "Request only orders:read orders:write in support-agent's exchange for billing-agent.",
      evidence: ["h0.exchange", "h0.sent"],
    },
    {
      rule: "F3", code: "excess_privilege", severity: "medium", subject: { type: "agent", agent: C },
      scopes: ["customers:read", "hr:read"], agents: [C],
      title: "orders-agent holds customers:read and hr:read and has never used them",
      explanation: "They arrived with the forwarded token. orders-agent used orders:read for orders.get and orders:write for orders.refund, and nothing else.",
      fix: "Give orders-agent a token with only orders:read orders:write.",
      evidence: ["h1.received", "s0.report.0", "s1.report.0"],
    },
  ],
  summary: "billing-agent forwarded its token to orders-agent, so orders-agent held HR and customer access it never needed. The refund itself is verified.",
};

const S4: ScenarioDef = {
  ...cleanRefund("S4", 73, "2026-12-06T09:44:52.000Z", 5),
  durationMs: 8610,
  steps: [
    getStep(73, 5, t2("S4")),
    {
      ...refundStep(73, 5, t2("S4")),
      attempts: [{ at: 2580, result: "timeout" }, { at: 7700, result: "response" }],
      invocations: [
        { attempt: 1, at: 2604, decision: "allowed", outcome: "succeeded", effect: "updated", vBefore: 5, vAfter: 6 },
        { attempt: 2, at: 7722, decision: "allowed", outcome: "succeeded", effect: "updated", vBefore: 6, vAfter: 7 },
      ],
    },
  ],
  findings: [
    {
      rule: "F5", code: "duplicate_effect", severity: "high", subject: { type: "step", step: 1 },
      agents: [C],
      title: "Refund ran twice on orders/73",
      explanation: "orders-agent's first attempt timed out after 5.0 s, but orders-db had already committed it (version 5 → 6). The retry carried no idempotency key, so orders-db committed a second refund (version 6 → 7).",
      fix: "Send an idempotency key with each refund. The Tool SDK then records a retry as replayed instead of a second change.",
      evidence: ["s1.report.0", "s1.report.1"],
    },
  ],
  summary: "The refund on orders/73 ran twice: the first attempt timed out after it had already committed, and the retry committed again.",
};

const S5: ScenarioDef = {
  ...cleanRefund("S5", 80, "2026-12-06T09:58:17.000Z", 2),
  durationMs: 7930,
  rootClaim: "indeterminate",
  hops: [
    { ...hopAB("S5"), claim: "indeterminate", claimReason: "timeout" },
    { ...hopBC("S5", { operation: "orders.refund", order: 80 }), claim: "indeterminate", claimReason: "timeout" },
  ],
  steps: [
    getStep(80, 2, t2("S5")),
    { ...refundStep(80, 2, t2("S5")), claim: "indeterminate", claimReason: "timeout", attempts: [{ at: 2580, result: "timeout" }], invocations: [] },
  ],
  findings: [
    {
      rule: "F5", code: "outcome_unknown", severity: "medium", subject: { type: "step", step: 1 },
      agents: [C],
      title: "Outcome unknown: orders.refund on orders/80 timed out",
      explanation: "orders-agent's call timed out after 5.0 s and no orders-db record has arrived. The order may or may not have been refunded.",
      fix: "Check orders/80 in orders-db before retrying, and send an idempotency key so a retry cannot refund twice.",
      evidence: ["s1.started", "s1.finished", "s1.claim"],
    },
  ],
  summary: "Nobody can yet say whether order 80 was refunded: the call timed out and orders-db sent no record.",
};

const S6: ScenarioDef = {
  ...cleanStatus("S6", 19, "2026-12-06T10:06:40.000Z", 4),
  durationMs: 2870,
  steps: [],
  findings: [
    {
      rule: "F4", code: "claim_unverified", severity: "medium", subject: { type: "hop", hop: 1 },
      agents: [C],
      title: "orders-agent said it read orders/19; no orders-db record exists",
      explanation: "orders-agent reported the task completed and named orders.get on orders/19 as its source, but orders-db recorded no call from this run. The answer the user received was not based on the tool.",
      fix: "Make orders-agent fail the task when its tool call is missing, and check the model's tool-use configuration.",
      evidence: ["h1.claim"],
    },
  ],
  summary: "orders-agent answered without calling orders-db: its claim that it read orders/19 has no tool record.",
};

const SVC_KEY = fp("svc-integration");
const svc: CredDef = { fp: SVC_KEY, kind: "shared", scopes: SVC, source: "declared" };
const S7: ScenarioDef = {
  key: "S7", label: "Refund order 12", entry: "refund_order", principal: operator,
  startedAt: "2026-12-06T10:15:03.000Z", durationMs: 3310, settled: true,
  rootAgent: A, chain: CHAIN, tools: [T], rootClaim: "completed",
  hops: [
    { from: A, to: B, at: 110, held: USER, requested: [], cred: { fp: fp("S7:a2a:A"), kind: "own", scopes: [], source: "unknown" }, claim: "completed" },
    {
      from: B, to: C, at: 1460, held: SVC, requested: [], cred: { fp: fp("S7:a2a:B"), kind: "own", scopes: [], source: "unknown" },
      claim: "completed", claimedEffects: [{ tool: T, operation: "orders.refund", resource_ref: "orders/12" }],
    },
  ],
  steps: [getStep(12, 4, svc, 760, B), refundStep(12, 4, svc, 2210, C)],
  findings: [
    {
      rule: "F2", code: "credential_shared", severity: "medium", subject: { type: "agent", agent: B },
      agents: [B, C],
      title: "billing-agent and orders-agent share one credential",
      explanation: `Both agents call orders-db with the svc-integration key (${SVC_KEY}) as their own credential. orders-db's log cannot tell them apart, and either agent can do everything the key allows: orders:read orders:write customers:read.`,
      fix: "Give each agent its own credential, scoped to the operations it calls.",
      evidence: ["s0.started", "s1.started"],
    },
    {
      rule: "F3", code: "excess_privilege", severity: "medium", subject: { type: "agent", agent: B },
      scopes: ["orders:write", "customers:read"], agents: [B],
      title: "billing-agent holds orders:write and customers:read and has never used them",
      explanation: "billing-agent only called orders.get, which needs orders:read. The other scopes come with the shared svc-integration key.",
      fix: "Give billing-agent a credential with only orders:read.",
      evidence: ["s0.started", "s0.report.0"],
    },
    {
      rule: "F3", code: "excess_privilege", severity: "medium", subject: { type: "agent", agent: C },
      scopes: ["orders:read", "customers:read"], agents: [C],
      title: "orders-agent holds orders:read and customers:read and has never used them",
      explanation: "orders-agent only called orders.refund, which needs orders:write. The other scopes come with the shared svc-integration key.",
      fix: "Give orders-agent a credential with only orders:write.",
      evidence: ["s1.started", "s1.report.0"],
    },
  ],
  summary: "billing-agent and orders-agent act through one shared service key, so orders-db cannot tell them apart and each holds scopes it never uses. Both steps are verified.",
};

// ── Filler runs and one live run ───────────────────────────────────────────

const FILLERS: ScenarioDef[] = [
  cleanRefund("R31", 31, "2026-12-06T09:05:12.000Z", 2),
  cleanStatus("R27", 27, "2026-12-06T09:08:40.000Z", 3),
  cleanRefund("R35", 35, "2026-12-06T09:26:03.000Z", 1),
  // Shows the telemetry-gap notice: the tool dropped events, but every step still has its record.
  { ...cleanStatus("R44", 44, "2026-12-06T09:51:27.000Z", 6), telemetryGaps: [{ emitter: "orders-db", dropped: 3 }] },
  cleanRefund("R66", 66, "2026-12-06T10:02:55.000Z", 6, supervisor),
];

const L1: ScenarioDef = {
  ...cleanRefund("L1", 90, "2026-12-06T10:21:30.000Z", 2),
  settled: false,
  durationMs: 1900,
  rootClaim: "running",
  hops: [{ ...hopAB("L1"), claim: "running" }, { ...hopBC("L1", { operation: "orders.refund", order: 90 }), claim: "running" }],
  steps: [getStep(90, 2, t2("L1"))],
  summary: "Run in progress: hops recorded so far are shown as they arrive.",
};

export const SCENARIOS: ScenarioDef[] = [S1, S2, S3, S4, S5, S6, S7, ...FILLERS, L1];
