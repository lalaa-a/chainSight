export const FINDING_TYPES = {
  authority_lost: { label: "Authority lost", severity: "high" },
  credential_forwarded: { label: "Credential forwarded", severity: "high" },
  credential_shared: { label: "Credential shared", severity: "high" },
  excess_privilege: { label: "Excess privilege", severity: "medium" },
  claim_contradicted: { label: "Claim contradicted", severity: "high" },
  claim_unverified: { label: "Claim unverified", severity: "medium" },
  duplicate_effect: { label: "Duplicate effect", severity: "high" },
  outcome_unknown: { label: "Outcome unknown", severity: "medium" },
} as const;

export type FindingCode = keyof typeof FINDING_TYPES;

export function isFindingCode(code: string | undefined): code is FindingCode {
  return code !== undefined && Object.hasOwn(FINDING_TYPES, code);
}
