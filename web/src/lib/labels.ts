/** User-facing words for API enums (docs/ui/ui-spec.md section 7). */
import type {
  ClaimStatus,
  CredentialKind,
  EffectKind,
  FindingCode,
  RunStatus,
  Severity,
  StepOutcome,
  Verdict,
} from "@/lib/api/types";

export const RUN_STATUSES: RunStatus[] = ["failed", "unverified", "flagged", "running", "verified"];

export const RUN_STATUS_LABEL: Record<RunStatus, string> = {
  running: "Running",
  failed: "Failed",
  unverified: "Unverified",
  flagged: "Flagged",
  verified: "Verified",
};

export const VERDICT_LABEL: Record<Verdict, string> = {
  verified: "Verified",
  contradicted: "Contradicted",
  unverified: "Unverified",
  indeterminate: "Indeterminate",
};

/** Agent voice: a claim is something an agent said, not a fact. */
export const CLAIM_LABEL: Record<ClaimStatus, string> = {
  completed: "said done",
  failed: "said failed",
  running: "reported running",
  indeterminate: "does not know",
};

export const OUTCOME_LABEL: Record<StepOutcome, string> = {
  succeeded: "succeeded",
  denied: "denied",
  failed: "failed",
  unknown: "no tool record",
};

export const EFFECT_LABEL: Record<EffectKind, string> = {
  none: "unchanged",
  created: "created",
  updated: "updated",
  deleted: "deleted",
};

export const SEVERITY_LABEL: Record<Severity, string> = { high: "High", medium: "Medium", low: "Low" };

export const FINDING_LABEL: Record<FindingCode, string> = {
  authority_lost: "Authority lost",
  credential_forwarded: "Credential forwarded",
  credential_shared: "Credential shared",
  excess_privilege: "Excess privilege",
  claim_contradicted: "Claim contradicted",
  claim_unverified: "Claim unverified",
  duplicate_effect: "Duplicate effect",
  outcome_unknown: "Outcome unknown",
};

export const FINDING_CODES = Object.keys(FINDING_LABEL) as FindingCode[];

export const CREDENTIAL_MEANING: Record<CredentialKind, string> = {
  own: "The agent's own credential, unrelated to the one it received",
  exchanged: "A new token issued for the callee through a token exchange",
  forwarded: "The same credential the agent received, passed on unchanged",
  shared: "One credential used as their own by two or more agents",
  unknown: "No credential seen, or one that could not be classified",
};

export const FLAGGED_HOP_LABEL = {
  authority_lost: "authority lost",
  credential_forwarded: "credential forwarded",
  chain_broken: "chain broken",
} as const;
