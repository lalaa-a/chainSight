/**
 * ChainSight query API — read models used by the dashboard.
 *
 * Canonical source for the response shapes of `/api/v1/...`
 * (docs/api/query-api.md is written from this file). Vocabulary and enums
 * follow docs/architecture/domain-model.md. Wire format is snake_case.
 *
 * In Round 3 this file is replaced by types generated from the FastAPI
 * OpenAPI schema (ADR-0011); until then the backend must match it.
 */

import type { FindingCode } from "../findings";

export type { FindingCode } from "../findings";

// ── Enums (domain-model §3) ────────────────────────────────────────────────

export type RunStatus = "running" | "failed" | "unverified" | "flagged" | "verified";
export type ClaimStatus = "running" | "completed" | "failed" | "indeterminate";
export type ClaimSubject = "run" | "hop" | "step";
export type Decision = "allowed" | "denied";
export type ToolOutcome = "succeeded" | "denied" | "failed";
export type StepOutcome = ToolOutcome | "unknown";
export type EffectKind = "none" | "created" | "updated" | "deleted";
export type Verdict = "verified" | "contradicted" | "unverified" | "indeterminate";
export type CredentialKind = "own" | "exchanged" | "forwarded" | "shared" | "unknown";
export type ContextPresence = "present" | "missing";
export type Severity = "high" | "medium" | "low";
export type RuleId = "F1" | "F2" | "F3" | "F4" | "F5";

// ── Shared pieces ──────────────────────────────────────────────────────────

/** On whose behalf: pseudonymous ref plus an opt-in, non-personal alias. */
export interface Principal {
  ref: string; // "u_7f3a9c21d0e4"
  alias: string | null; // "demo-operator"
}

/** A credential as described by an SDK. The credential itself is never stored. */
export interface CredentialView {
  fp: string; // "fp_3f9a1c07b2e4d5a6c8e1"
  kind: CredentialKind;
  scopes: string[];
  scope_source: "jwt" | "declared" | "unknown";
  aud: string[];
  act_chain: string[];
  expires_at: string | null;
  salt_epoch: number; // fingerprints compare only within one epoch
}

export interface ClaimedEffect {
  tool: string;
  operation: string;
  resource_ref: string | null;
}

export interface StepCounts {
  total: number;
  verified: number;
  contradicted: number;
  unverified: number;
  indeterminate: number;
}

export interface FindingCounts {
  high: number;
  medium: number;
  low: number;
}

// ── Runs list: GET /api/v1/projects/{project}/runs ─────────────────────────

export interface RunSummary {
  trace_id: string;
  /** Developer-supplied, non-personal ("Refund order 42"). Null until run.started arrives. */
  label: string | null;
  entry_operation: string | null; // "refund_order"
  principal: Principal | null;
  root_agent: string;
  chain: string[]; // agents along the deepest path, root first
  tools: string[];
  status: RunStatus;
  root_claim: ClaimStatus | null;
  steps: StepCounts;
  findings: FindingCounts;
  top_finding: { code: FindingCode; severity: Severity; title: string } | null;
  /** The hop the runs-list mini chain marks: lost authority, forwarding, or a broken chain. */
  flagged_hop: {
    from_agent: string;
    to_agent: string;
    reason: "authority_lost" | "credential_forwarded" | "chain_broken";
  } | null;
  started_at: string;
  ended_at: string | null;
  duration_ms: number | null;
  settled: boolean;
  orphan: boolean; // started without upstream context
}

export interface RunFinding {
  code: string;
  severity?: Severity | null;
  title: string;
}

export interface RunListItem extends RunSummary {
  finding_items: RunFinding[];
}

export interface RunsPage {
  items: RunListItem[];
  counts: Record<RunStatus, number>;
  next_cursor: string | null;
}

export interface RunsQuery {
  status?: RunStatus;
  finding?: FindingCode;
  agent?: string;
  q?: string; // trace id prefix or label text
  sort?: "attention" | "newest";
  cursor?: string;
  limit?: number; // default 50, max 200
}

// ── Run chain: GET /api/v1/projects/{project}/runs/{trace_id} ─────────────

export interface ChainNode {
  id: string; // agent or tool name; "principal" for the user
  kind: "principal" | "agent" | "tool";
  name: string;
  /** The node's own claim about its delegated task (agents only). */
  claim: ClaimStatus | null;
  /** Worst verdict in the node's subtree, so a relayed false claim is visible. */
  claim_verdict: Verdict | null;
  credential_kinds: CredentialKind[];
}

export interface HopSummary {
  hop_id: string;
  parent_span_id: string | null;
  from_agent: string;
  to_agent: string;
  chain: string[];
  sent_at: string;
  received_at: string | null; // null → chain broken at this hop
  held_scopes: string[];
  requested_scopes: string[];
  delegated_scopes: string[];
  removed_scopes: string[];
  added_scopes: string[];
  credential: CredentialView; // outbound, as the caller attached it
  context: ContextPresence;
  authority_changed: boolean;
  claim: ClaimStatus | null; // callee's status for the delegated task
  claim_verdict: Verdict | null;
  finding_ids: string[];
}

export interface StepSummary {
  step_id: string;
  hop_id: string | null;
  agent: string;
  tool: string;
  operation: string;
  resource_ref: string | null;
  required_scopes: string[];
  attempts: number;
  claim: ClaimStatus | null;
  outcome: StepOutcome;
  effect: EffectKind;
  /** Record version before the first and after the last tool invocation; null without a tool record. */
  version_before: number | null;
  version_after: number | null;
  verdict: Verdict;
  duplicate_effect: boolean;
  started_at: string;
  finding_ids: string[];
}

export interface Claim {
  subject: ClaimSubject;
  subject_id: string;
  agent: string;
  status: ClaimStatus;
  reason_code: string | null; // "timeout", "tool_error", …
  claimed_effects: ClaimedEffect[];
  reported_at: string;
  event_id: string;
}

export interface Finding {
  finding_id: string;
  rule: RuleId;
  code: FindingCode;
  severity: Severity;
  subject: { type: "hop" | "step" | "agent" | "run"; id: string };
  /** Scopes the finding is about (F1: the lost scope, F3: unused scopes); may be empty. */
  scopes: string[];
  /** Agents involved (F2 names both); may be empty. */
  agents: string[];
  title: string;
  explanation: string;
  suggested_fix: string;
  evidence_event_ids: string[];
  ruleset_version: string;
}

export interface RunDetail {
  run: RunSummary & {
    ruleset_version: string;
    telemetry_gaps: { emitter: string; dropped: number }[];
  };
  /** One-sentence explanation built from the top findings. */
  summary: string;
  nodes: ChainNode[]; // principal, agents in order, then tools
  hops: HopSummary[]; // causal order
  steps: StepSummary[]; // causal order
  findings: Finding[]; // severity, then causal position
  claims: Claim[]; // run- and hop-level claims
}

// ── Hop detail: GET …/runs/{trace_id}/hops/{hop_id} ───────────────────────

export interface Exchange {
  method: "rfc8693" | "custom";
  requested_scopes: string[];
  granted_scopes: string[];
  subject_fp: string;
  result_fp: string;
  at: string;
}

export interface HopDetail extends HopSummary {
  inbound_credential: CredentialView | null; // as the callee saw it
  exchange: Exchange | null;
  a2a: { task_id: string | null; context_id: string | null; message_id: string | null };
  /** Steps below this hop and what their tool decided. */
  downstream: {
    step_id: string;
    tool: string;
    operation: string;
    required_scopes: string[];
    decision: Decision | null;
    missing_scopes: string[];
  }[];
  claimed_effects: ClaimedEffect[];
}

// ── Verification: GET …/runs/{trace_id}/steps/{step_id} ───────────────────

export interface Invocation {
  invocation_id: string;
  attempt: number;
  received_at: string;
  context: ContextPresence;
  credential: CredentialView; // as the tool saw it
  decision: {
    result: Decision;
    reason_code: string | null; // "missing_scope", "invalid_token", …
    required_scopes: string[];
    missing_scopes: string[];
  };
  outcome: ToolOutcome;
  effect: {
    kind: EffectKind;
    resource_ref: string | null;
    version_before: number | null;
    version_after: number | null;
    digest_after: string | null;
  };
  idempotency: { key_hash: string | null; replayed: boolean };
  event_id: string;
}

export interface AgentAttempt {
  attempt: number;
  started_at: string;
  credential: CredentialView;
  result: "response" | "timeout" | "error";
}

export interface StepDetail extends StepSummary {
  claims: Claim[];
  agent_attempts: AgentAttempt[];
  invocations: Invocation[];
  /** One sentence: "Claimed done, verified denied, record unchanged." (ui-spec section 7) */
  explanation: string;
}

// ── Permissions report: GET /api/v1/projects/{project}/permissions ────────

export interface AgentPermissions {
  agent: string;
  granted: string[];
  used: string[];
  requested_only: string[];
  unused: string[];
  suggested: string[];
  sensitive_unused: string[];
  credential_kinds: Partial<Record<CredentialKind, number>>; // calls per kind
  runs_observed: number;
  confidence: "low" | "ok";
  last_seen: string;
  /** Recent findings about this agent, with the run each came from. */
  findings: { finding_id: string; trace_id: string; code: FindingCode; severity: Severity; title: string }[];
}

export interface PermissionsReport {
  window: { label: "7d" | "30d"; from: string; to: string };
  scopes: string[]; // every scope seen, for matrix columns
  agents: AgentPermissions[];
  generated_at: string;
  ruleset_version: string;
}

// ── Evidence export: GET …/runs/{trace_id}/export ──────────────────────────

export interface EvidenceBundle {
  bundle_version: 1;
  generated_at: string;
  project: string;
  run: RunDetail;
  hops: HopDetail[];
  steps: StepDetail[];
  sha256: string; // over the canonical JSON of the fields above
}

// ── Projects, setup and keys ───────────────────────────────────────────────

/** GET /api/v1/auth/me */
export interface Me {
  user_id: string;
  email: string;
  memberships: { project: string; role: "owner" | "member" }[];
}

export interface ProjectSummary {
  slug: string;
  name: string;
  created_at: string;
  runs_7d: number;
  status_counts: Record<RunStatus, number>;
}

export interface ProjectSettings {
  ruleset_version: string; // read-only
  retention_days: number;
  settle_after_s: number;
  sensitive_scope_patterns: string[];
  identity_scopes: string[];
}

export interface ApiKey {
  key_id: string;
  role: "agent" | "tool";
  bound_name: string | null; // tool keys are bound to one tool
  label: string;
  prefix: string; // role prefix + first 8 secret characters: "csk_agent_7Hq2b9Xa"
  created_at: string;
  last_used_at: string | null;
  revoked_at: string | null;
}

/** Returned once by POST …/keys; the secret is never shown again. */
export interface CreatedApiKey extends ApiKey {
  secret: string;
}

export interface SetupStatus {
  project: ProjectSummary;
  keys: ApiKey[];
  ingest_url: string;
  first_event_at: string | null;
  agents_seen: { name: string; last_seen: string; events_24h: number }[];
  tools_seen: { name: string; last_seen: string; operations: string[] }[];
  context_missing_calls: number;
  unlinked_tool_reports: number;
}

// ── Errors (RFC 9457 problem details) ──────────────────────────────────────

export interface Problem {
  type: string;
  title: string;
  status: number;
  detail?: string;
  instance?: string;
}
