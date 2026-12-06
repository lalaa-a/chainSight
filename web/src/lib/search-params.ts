import type { FindingCode, RunsQuery, RunStatus } from "@/lib/api/types";
import { FINDING_CODES, RUN_STATUSES } from "./labels";

export type SearchParams = Record<string, string | string[] | undefined>;

export const one = (v: string | string[] | undefined) => (Array.isArray(v) ? v[0] : v);

/** URL → RunsQuery, dropping anything the API would reject. */
export function parseRunsQuery(sp: SearchParams): RunsQuery {
  const status = one(sp.status);
  const finding = one(sp.finding);
  const q = one(sp.q)?.trim();
  return {
    status: RUN_STATUSES.includes(status as RunStatus) ? (status as RunStatus) : undefined,
    finding: FINDING_CODES.includes(finding as FindingCode) ? (finding as FindingCode) : undefined,
    q: q || undefined,
    sort: one(sp.sort) === "newest" ? "newest" : "attention",
  };
}
