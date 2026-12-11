import type { StepSummary } from "@/lib/api/types";
import { EFFECT_LABEL } from "@/lib/labels";
import { ClaimBadge, OutcomeMark, ScopeList, VerdictBadge } from "../marks";
import { DrawerLink } from "./drawer-link";

const th = "px-3 py-2 text-left text-[12px] font-semibold text-ink-3";

export function recordText(s: Pick<StepSummary, "version_before" | "version_after" | "effect">): string {
  if (s.version_before === null || s.version_after === null) return "no record";
  if (s.version_before === s.version_after) return `v${s.version_after}, ${EFFECT_LABEL.none}`;
  return `v${s.version_before} → v${s.version_after}`;
}

export function StepsTable({
  steps,
  running,
  provisional,
  gap,
}: {
  steps: StepSummary[];
  running: boolean;
  provisional: boolean;
  gap: boolean;
}) {
  return (
    <div className="relative overflow-x-auto rounded-xl border border-rule bg-paper">
      <table className="w-full min-w-[860px] border-collapse">
        <caption className="sr-only">Tool steps in causal order. Each row opens its verification.</caption>
        <thead className="border-b border-rule">
          <tr>
            <th scope="col" className={th}>Step</th>
            <th scope="col" className={th}>Needs</th>
            <th scope="col" className={th}>Agent said</th>
            <th scope="col" className={th}>Tool recorded</th>
            <th scope="col" className={th}>Record</th>
            <th scope="col" className={th}>Verdict</th>
            <th scope="col" className={`${th} text-right`}>Attempts</th>
          </tr>
        </thead>
        <tbody>
          {steps.map((s) => (
            <tr key={s.step_id} className="relative border-b border-rule-2 align-middle last:border-b-0 hover:bg-paper-2 focus-within:bg-paper-2">
              <td className="px-3 py-2.5">
                <DrawerLink
                  kind="step"
                  id={s.step_id}
                  className="font-mono text-[13px] font-semibold text-ink outline-none after:absolute after:inset-0 after:content-[''] hover:underline focus-visible:after:rounded-sm focus-visible:after:outline-2 focus-visible:after:outline-link"
                >
                  {s.operation}
                </DrawerLink>
                <span className="ml-1.5 font-mono text-[12.5px] text-ink-2">{s.resource_ref}</span>
                <p className="text-[12.5px] text-ink-3">
                  by {s.agent} on {s.tool}
                </p>
              </td>
              <td className="px-3 py-2.5">
                <ScopeList scopes={s.required_scopes} />
              </td>
              <td className="px-3 py-2.5">
                <ClaimBadge claim={s.claim} verdict={running ? null : s.verdict} pending={running && s.claim === "running"} />
              </td>
              <td className="px-3 py-2.5">
                <OutcomeMark outcome={s.outcome} />
              </td>
              <td className="whitespace-nowrap px-3 py-2.5 font-mono text-[12.5px] text-ink-2">{recordText(s)}</td>
              <td className="px-3 py-2.5">
                {/* Unsettled, so never final (domain-model §4): pending without a tool record, provisional with one. */}
                <VerdictBadge verdict={s.verdict} pending={running && s.outcome === "unknown"} provisional={provisional || running} gap={gap} />
              </td>
              <td className="px-3 py-2.5 text-right text-[13px] text-ink-2">
                {s.attempts}
                {s.duplicate_effect && (
                  <span className="ml-1.5 rounded-[5px] bg-warn-bg px-1.5 py-px text-[12px] font-semibold text-warn">ran twice</span>
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
