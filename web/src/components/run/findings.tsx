import type { Finding } from "@/lib/api/types";
import { cx } from "@/lib/cx";
import { FINDING_LABEL } from "@/lib/labels";
import { SeverityBadge } from "../marks";
import { DrawerLink } from "./drawer-link";

/** One finding: what the rule saw, why it matters, and what to change. */
export function FindingCard({
  finding: f,
  compact = false,
  hopId,
}: {
  finding: Finding;
  compact?: boolean;
  /** Enclosing hop of a step subject; findings open the hop when it exists. */
  hopId?: string | null;
}) {
  const target =
    f.subject.type === "hop"
      ? { kind: "hop" as const, id: f.subject.id, label: "View hop details" }
      : f.subject.type === "step" && hopId
        ? { kind: "hop" as const, id: hopId, label: "View hop details" }
        : f.subject.type === "step"
          ? { kind: "step" as const, id: f.subject.id, label: "View step details" }
          : null;
  const subjectLink = target ? (
    <DrawerLink kind={target.kind} id={target.id} className="rounded text-[13px] font-semibold text-link hover:underline">
      {target.label}
    </DrawerLink>
  ) : null;

  return (
    <article className={cx("rounded-xl border border-rule bg-paper", compact ? "p-3" : "p-4")}>
      <div className="flex flex-wrap items-center gap-2">
        <SeverityBadge severity={f.severity} />
        <span className="text-[12.5px] font-semibold text-ink-2">
          {f.rule} {FINDING_LABEL[f.code]}
        </span>
      </div>
      <h3 className={cx("mt-1.5 font-bold text-ink", compact ? "text-[14px]" : "text-[15px]")}>{f.title}</h3>
      <p className="mt-1 max-w-[80ch] text-[13.5px] text-ink-2">{f.explanation}</p>
      {!compact && (
        <p className="mt-2 max-w-[80ch] text-[13.5px] text-ink">
          <span className="font-semibold">Suggested fix: </span>
          {f.suggested_fix}
        </p>
      )}
      <div className="mt-2.5 flex flex-wrap items-center gap-x-4 gap-y-1">
        {!compact && subjectLink}
        <details className="text-[12.5px] text-ink-3">
          <summary className="cursor-pointer rounded hover:text-ink">
            Evidence events ({f.evidence_event_ids.length})
          </summary>
          <ul className="mt-1 space-y-0.5 font-mono text-[12px] text-ink-2">
            {f.evidence_event_ids.map((id) => (
              <li key={id}>{id}</li>
            ))}
          </ul>
          <p className="mt-1">
            Finding <span className="font-mono">{f.finding_id}</span>, ruleset {f.ruleset_version}
          </p>
        </details>
      </div>
    </article>
  );
}

export function FindingList({
  findings,
  compact = false,
  hopByStep,
}: {
  findings: Finding[];
  compact?: boolean;
  /** step id -> enclosing hop id, so step findings can open the hop instead. */
  hopByStep?: Record<string, string | null>;
}) {
  return (
    <div className="space-y-3">
      {findings.map((f) => (
        <FindingCard
          key={f.finding_id}
          finding={f}
          compact={compact}
          hopId={f.subject.type === "step" ? hopByStep?.[f.subject.id] : null}
        />
      ))}
    </div>
  );
}
