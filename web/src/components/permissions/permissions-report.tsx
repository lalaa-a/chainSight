import Link from "next/link";
import type { ReactNode } from "react";
import type { AgentPermissions, PermissionsReport } from "@/lib/api/types";
import { cx } from "@/lib/cx";
import { dateTime } from "@/lib/format";
import { FINDING_LABEL } from "@/lib/labels";
import { isSensitive } from "@/lib/scopes";
import { CopyButton } from "../copy-button";
import { IconLock } from "../icons";
import { ScopeList, SeverityBadge } from "../marks";

type CellState = "used" | "requested_only" | "unused" | "not_assessed" | "not_granted";

function cellState(a: AgentPermissions, scope: string): CellState {
  if (a.used.includes(scope)) return "used";
  if (a.requested_only.includes(scope)) return "requested_only";
  if (a.unused.includes(scope)) return "unused";
  // Granted but in no list: an identity scope, which F3 ignores (findings-rules section 4).
  return a.granted.includes(scope) ? "not_assessed" : "not_granted";
}

const CELL_TEXT: Record<CellState, string> = {
  used: "used",
  requested_only: "requested for later steps only",
  unused: "granted but never used",
  not_assessed: "identity scope, not assessed",
  not_granted: "not granted",
};

function CellMark({ state }: { state: CellState }) {
  if (state === "not_granted") return <span className="text-ink-3">–</span>;
  return (
    <svg width="18" height="18" viewBox="0 0 18 18" aria-hidden focusable="false" className="inline-block">
      {state === "used" && <rect x="2" y="2" width="14" height="14" rx="3" className="fill-lane" />}
      {state === "requested_only" && <rect x="2.75" y="2.75" width="12.5" height="12.5" rx="3" className="fill-none stroke-lane" strokeWidth="1.6" />}
      {state === "not_assessed" && <circle cx="9" cy="9" r="3.2" className="fill-none stroke-ink-3" strokeWidth="1.6" />}
      {state === "unused" && (
        <>
          <rect x="2.75" y="2.75" width="12.5" height="12.5" rx="3" className="fill-warn-bg stroke-warn" strokeWidth="1.6" strokeDasharray="3 2" />
          <path d="M9 5.6v4.2M9 12.2v.1" className="stroke-warn" strokeWidth="2" strokeLinecap="round" />
        </>
      )}
    </svg>
  );
}

export function PermissionsMatrix({ report, patterns }: { report: PermissionsReport; patterns: string[] }) {
  return (
    <div role="region" aria-label="Permissions matrix" tabIndex={0} className="relative overflow-x-auto rounded-xl border border-rule bg-paper">
      <table className="w-full min-w-[640px] border-collapse">
        <caption className="sr-only">Scopes granted and used by each agent in the last {report.window.label}</caption>
        <thead>
          <tr className="border-b border-rule">
            <th scope="col" className="px-4 py-2.5 text-left text-[12px] font-semibold text-ink-3">
              Agent
            </th>
            {report.scopes.map((s) => (
              <th key={s} scope="col" className="px-3 py-2.5 text-center font-mono text-[12px] font-normal text-ink-2">
                <span className="inline-flex items-center gap-1">
                  {s}
                  {isSensitive(s, patterns) && (
                    <>
                      <span title="Sensitive scope" className="inline-flex">
                        <IconLock size={11} className="text-ink-3" />
                      </span>
                      <span className="sr-only">(sensitive)</span>
                    </>
                  )}
                </span>
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {report.agents.map((a) => (
            <tr key={a.agent} className="border-b border-rule-2 last:border-b-0">
              <th scope="row" className="px-4 py-2.5 text-left text-[13.5px] font-semibold text-ink">
                {a.agent}
              </th>
              {report.scopes.map((s) => {
                const state = cellState(a, s);
                const sensitive = isSensitive(s, patterns);
                return (
                  <td
                    key={s}
                    className={cx("px-3 py-2.5 text-center", state === "unused" && sensitive && "bg-warn-bg/60")}
                    aria-label={`${a.agent}, ${s}: ${CELL_TEXT[state]}${sensitive ? ", sensitive" : ""}`}
                  >
                    <CellMark state={state} />
                  </td>
                );
              })}
            </tr>
          ))}
        </tbody>
      </table>
      <ul className="flex flex-wrap gap-x-5 gap-y-1.5 border-t border-rule-2 px-4 py-2.5 text-[12.5px] text-ink-2">
        {(["used", "requested_only", "unused", "not_assessed", "not_granted"] as const).map((s) => (
          <li key={s} className="flex items-center gap-1.5">
            <CellMark state={s} />
            {CELL_TEXT[s]}
          </li>
        ))}
        <li className="flex items-center gap-1.5">
          <IconLock size={12} className="text-ink-3" />
          sensitive scope
        </li>
      </ul>
    </div>
  );
}

function Row({ label, children }: { label: string; children: ReactNode }) {
  return (
    <>
      <dt className="pt-0.5 text-[12.5px] text-ink-3">{label}</dt>
      <dd className="min-w-0">{children}</dd>
    </>
  );
}

export function AgentCard({ agent: a, project, patterns }: { agent: AgentPermissions; project: string; patterns: string[] }) {
  const sensitive = a.granted.filter((s) => isSensitive(s, patterns));
  const kinds = Object.entries(a.credential_kinds).filter(([, n]) => (n ?? 0) > 0);
  return (
    <article className="rounded-xl border border-rule bg-paper p-4" aria-labelledby={`agent-${a.agent}`}>
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h3 id={`agent-${a.agent}`} className="text-[16px] font-bold text-ink">
          {a.agent}
        </h3>
        <p className="text-[12.5px] text-ink-3">
          {a.confidence === "low" ? (
            <span className="font-semibold text-warn">Low confidence: fewer than 5 runs</span>
          ) : (
            <>{a.runs_observed} runs observed</>
          )}
          , last seen <time dateTime={a.last_seen}>{dateTime(a.last_seen)}</time>
        </p>
      </div>
      <dl className="mt-3 grid grid-cols-[auto_1fr] gap-x-4 gap-y-2.5">
        <Row label="Granted">
          <ScopeList scopes={a.granted} sensitive={sensitive} />
        </Row>
        <Row label="Used">
          <ScopeList scopes={a.used} sensitive={sensitive} />
        </Row>
        <Row label="Never used">
          <ScopeList scopes={a.unused} sensitive={sensitive} state={() => "removed"} />
          {a.sensitive_unused.length > 0 && (
            <p className="mt-1 text-[12.5px] font-semibold text-warn">
              {a.sensitive_unused.length === 1 ? "1 sensitive scope" : `${a.sensitive_unused.length} sensitive scopes`} held for nothing
            </p>
          )}
        </Row>
        <Row label="Suggested">
          <div className="flex flex-wrap items-center gap-2">
            <ScopeList scopes={a.suggested} />
            <CopyButton value={a.suggested.join(" ")} srLabel={`suggested scopes for ${a.agent}`} className="px-1.5 py-0.5" />
          </div>
        </Row>
        <Row label="Calls by credential">
          <p className="text-[13px] text-ink-2">
            {kinds.map(([k, n], i) => (
              <span key={k}>
                {i > 0 && ", "}
                <span className={k === "forwarded" || k === "shared" ? "font-semibold text-flag" : undefined}>{k}</span> {n}
              </span>
            ))}
          </p>
        </Row>
        {a.findings.length > 0 && (
          <Row label="Findings">
            <ul className="space-y-1.5">
              {a.findings.map((f) => (
                <li key={f.finding_id} className="flex items-start gap-2 text-[13px]">
                  <SeverityBadge severity={f.severity} />
                  <span className="min-w-0 [overflow-wrap:anywhere]">
                    <Link href={`/p/${project}/runs/${f.trace_id}`} className="font-semibold text-link hover:underline">
                      {FINDING_LABEL[f.code]}
                    </Link>
                    <span className="text-ink-2">: {f.title}</span>
                  </span>
                </li>
              ))}
            </ul>
          </Row>
        )}
      </dl>
    </article>
  );
}
