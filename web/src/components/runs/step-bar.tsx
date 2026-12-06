import type { StepCounts } from "@/lib/api/types";
import { cx } from "@/lib/cx";

/** Steps by verdict: solid where a tool record decides, hollow or hatched where none does. */
export function StepBar({ counts, running = false }: { counts: StepCounts; running?: boolean }) {
  if (counts.total === 0) {
    return <span className="text-[12.5px] text-ink-3">{running ? "No tool calls yet" : "No tool calls"}</span>;
  }
  const parts = [
    { n: counts.verified, cls: "bg-ok", label: "verified" },
    { n: counts.contradicted, cls: "bg-bad", label: "contradicted" },
    { n: counts.unverified, cls: "border border-dashed border-warn", label: "unverified" },
    { n: counts.indeterminate, cls: "hatch border border-unk/50", label: "indeterminate" },
  ].filter((p) => p.n > 0);
  const alt = parts.map((p) => `${p.n} ${p.label}`).join(", ");
  return (
    <div className="flex items-center gap-2">
      <div role="img" aria-label={`${counts.total} steps: ${alt}`} className="flex h-2.5 w-20 shrink-0 gap-0.5">
        {parts.flatMap((p) =>
          Array.from({ length: p.n }, (_, i) => (
            <span key={`${p.label}${i}`} className={cx("h-full flex-1 rounded-[2px]", p.cls, running && "opacity-70")} />
          )),
        )}
      </div>
      <span className="whitespace-nowrap text-[12.5px] text-ink-2">
        {counts.verified} of {counts.total} verified{running ? " so far" : ""}
      </span>
    </div>
  );
}
