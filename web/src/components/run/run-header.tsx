import type { ReactNode } from "react";
import type { HopDetail, RunDetail, RunStatus, StepDetail } from "@/lib/api/types";
import { cx } from "@/lib/cx";
import { day, duration, time } from "@/lib/format";
import { CopyButton } from "../copy-button";
import { IconAlert, IconCheck, IconFlag, IconHelp, IconX } from "../icons";
import { ClaimBadge, LiveDot, RunStatusBadge, Time } from "../marks";
import { API_MODE } from "@/lib/api/client";
import { ExportButton } from "./export-button";

function Fact({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="min-w-0">
      <dt className="text-[12px] text-ink-3">{label}</dt>
      <dd className="mt-0.5 text-[13.5px] text-ink">{children}</dd>
    </div>
  );
}

export function RunHeader({
  project,
  detail,
  hops,
  steps,
}: {
  project: string;
  detail: RunDetail;
  hops: HopDetail[];
  steps: StepDetail[];
}) {
  const r = detail.run;
  const running = r.status === "running";
  const rootNode = detail.nodes.find((n) => n.name === r.root_agent);
  return (
    <header>
      <div className="flex flex-wrap items-start gap-x-6 gap-y-3">
        <div className="min-w-0 flex-1">
          <RunStatusBadge status={r.status} provisional={!r.settled && !running} />
          <h1 className="mt-2 text-[26px] font-bold leading-tight tracking-tight text-ink">
            {r.label ?? r.entry_operation ?? "Unlabelled run"}
          </h1>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <CopyButton icon="link" label="Copy link" copiedLabel="Link copied" />
          <ExportButton project={project} run={detail} hops={hops} steps={steps} live={API_MODE === "live"} />
        </div>
      </div>

      <dl className="mt-4 grid grid-cols-2 gap-x-8 gap-y-3 sm:grid-cols-3 xl:flex xl:flex-wrap">
        <Fact label="Trace id">
          <span className="inline-flex flex-wrap items-center gap-2">
            <span className="break-all font-mono text-[12.5px]">{r.trace_id}</span>
            <CopyButton value={r.trace_id} srLabel="trace id" className="px-1.5 py-0.5" />
          </span>
        </Fact>
        <Fact label="On behalf of">
          {r.principal ? (
            <>
              {r.principal.alias && <span className="font-semibold">{r.principal.alias} </span>}
              <span className="font-mono text-[12.5px] text-ink-2">{r.principal.ref}</span>
            </>
          ) : (
            <span className="text-ink-3">unknown</span>
          )}
        </Fact>
        <Fact label="Started">
          <Time iso={r.started_at}>
            {day(r.started_at)}, {time(r.started_at)} UTC
          </Time>
        </Fact>
        <Fact label={running ? "Running" : "Took"}>
          {running ? (
            <span className="inline-flex items-center gap-1.5 text-live">
              <LiveDot /> still running
            </span>
          ) : (
            duration(r.duration_ms)
          )}
        </Fact>
        <Fact label="Ruleset">{r.ruleset_version}</Fact>
      </dl>

      <p className="mt-4 flex flex-wrap items-center gap-1.5 text-[13.5px] text-ink-2">
        <span>
          <span className="font-semibold text-ink">{r.root_agent}</span> told the user
        </span>
        <ClaimBadge claim={r.root_claim} verdict={rootNode?.claim_verdict} agent={r.root_agent} pending={running} />
      </p>
    </header>
  );
}

const BANNER: Record<RunStatus, { cls: string; icon: ReactNode }> = {
  failed: { cls: "border-bad/35 bg-bad-bg", icon: <IconX size={18} strokeWidth={2.2} className="text-bad" /> },
  unverified: { cls: "border-warn/50 border-dashed bg-warn-bg", icon: <IconAlert size={18} className="text-warn" /> },
  flagged: { cls: "border-flag/35 bg-flag-bg", icon: <IconFlag size={18} className="text-flag" /> },
  running: { cls: "border-live/35 bg-live-bg", icon: <LiveDot className="mt-1.5" /> },
  verified: { cls: "border-ok/35 bg-ok-bg", icon: <IconCheck size={18} strokeWidth={2.2} className="text-ok" /> },
};

export function SummaryBanner({ detail }: { detail: RunDetail }) {
  const r = detail.run;
  const b = BANNER[r.status];
  const provisional = !r.settled && r.status !== "running";
  return (
    <div className="mt-6 space-y-2">
      <p className={cx("flex items-start gap-3 rounded-xl border px-4 py-3 text-[15px] font-medium leading-snug text-ink", b.cls)}>
        <span className="mt-0.5 shrink-0">{b.icon}</span>
        <span>
          {provisional && <span className="font-bold">Provisional: </span>}
          {detail.summary}
          {provisional && <span className="text-ink-2"> Verdicts may change until the run settles.</span>}
        </span>
      </p>
      {r.telemetry_gaps.length > 0 && (
        <p className="flex items-start gap-3 rounded-xl border border-rule bg-paper px-4 py-2.5 text-[13.5px] text-ink-2">
          <IconHelp size={16} className="mt-0.5 shrink-0 text-unk" />
          Some events were dropped ({r.telemetry_gaps.map((g) => `${g.emitter}: ${g.dropped}`).join(", ")}). An
          unverified result may be a telemetry gap, not the agent&apos;s fault.
        </p>
      )}
      {r.orphan && (
        <p className="flex items-start gap-3 rounded-xl border border-dashed border-rule bg-paper px-4 py-2.5 text-[13.5px] text-ink-2">
          <IconHelp size={16} className="mt-0.5 shrink-0 text-unk" />
          This run started without upstream context, so the user and any earlier hops are unknown.
        </p>
      )}
    </div>
  );
}
