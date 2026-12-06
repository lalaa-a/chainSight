import Link from "next/link";
import type { RunSummary } from "@/lib/api/types";
import { day, duration, shortId, time } from "@/lib/format";
import { LiveDot, RunStatusBadge, SeverityBadge, Time } from "../marks";
import { MiniChain } from "./mini-chain";
import { StepBar } from "./step-bar";

const th = "px-3 py-2 text-left text-[12px] font-semibold text-ink-3";

export function RunsTable({ project, runs }: { project: string; runs: RunSummary[] }) {
  return (
    <div className="relative overflow-x-auto rounded-xl border border-rule bg-paper">
      <table className="w-full min-w-[920px] border-collapse">
        <caption className="sr-only">Runs, most urgent first. Each row opens the run.</caption>
        <thead className="border-b border-rule">
          <tr>
            <th scope="col" className={th}>Status</th>
            <th scope="col" className={th}>Run</th>
            <th scope="col" className={th}>Chain</th>
            <th scope="col" className={th}>Steps</th>
            <th scope="col" className={th}>Findings</th>
            <th scope="col" className={th}>Started</th>
            <th scope="col" className={`${th} text-right`}>Took</th>
          </tr>
        </thead>
        <tbody>
          {runs.map((r) => (
            <RunRow key={r.trace_id} project={project} run={r} />
          ))}
        </tbody>
      </table>
    </div>
  );
}

function RunRow({ project, run: r }: { project: string; run: RunSummary }) {
  const total = r.findings.high + r.findings.medium + r.findings.low;
  const running = r.status === "running";
  return (
    <tr className="relative border-b border-rule-2 align-top last:border-b-0 hover:bg-paper-2 focus-within:bg-paper-2">
      <td className="px-3 py-3">
        <RunStatusBadge status={r.status} provisional={!r.settled && !running} />
      </td>
      <td className="min-w-[220px] max-w-[280px] px-3 py-3">
        <Link
          href={`/p/${project}/runs/${r.trace_id}`}
          className="font-semibold text-ink outline-none after:absolute after:inset-0 after:content-[''] hover:underline focus-visible:after:rounded-sm focus-visible:after:outline-2 focus-visible:after:outline-link"
        >
          {r.label ?? r.entry_operation ?? "Unlabelled run"}
        </Link>
        <p className="mt-0.5 text-[12.5px] text-ink-3">
          <span className="font-mono text-ink-2">{shortId(r.trace_id)}</span>
          {r.principal && <span className="whitespace-nowrap"> for {r.principal.alias ?? r.principal.ref}</span>}
        </p>
        {r.orphan && <p className="mt-1 text-[12px] text-ink-3">No upstream context</p>}
      </td>
      <td className="px-3 py-3.5">
        <MiniChain run={r} />
      </td>
      <td className="px-3 py-3.5">
        <StepBar counts={r.steps} running={running} />
      </td>
      <td className="max-w-[300px] px-3 py-3">
        {r.top_finding ? (
          <div className="flex items-start gap-2">
            <SeverityBadge severity={r.top_finding.severity} />
            <p className="line-clamp-2 text-[13px] text-ink">
              {r.top_finding.title}
              {total > 1 && <span className="text-ink-3"> and {total - 1} more</span>}
            </p>
          </div>
        ) : (
          <span className="text-[12.5px] text-ink-3">{running ? "After it settles" : "None"}</span>
        )}
      </td>
      <td className="whitespace-nowrap px-3 py-3 text-[13px] text-ink-2">
        <Time iso={r.started_at}>
          {day(r.started_at)}, {time(r.started_at, false)}
        </Time>
      </td>
      <td className="whitespace-nowrap px-3 py-3 text-right text-[13px] text-ink-2">
        {running ? (
          <span className="inline-flex items-center gap-1.5 text-live">
            <LiveDot />
            running
          </span>
        ) : (
          duration(r.duration_ms)
        )}
      </td>
    </tr>
  );
}

/** Runs still in progress, pinned above the table (domain-model section 5). */
export function LiveStrip({ project, runs }: { project: string; runs: RunSummary[] }) {
  if (!runs.length) return null;
  return (
    <ul aria-label="Running now" className="mb-4 space-y-1.5">
      {runs.map((r) => (
        <li key={r.trace_id}>
          <Link
            href={`/p/${project}/runs/${r.trace_id}`}
            className="flex flex-wrap items-center gap-x-4 gap-y-1 rounded-lg border border-live/30 bg-live-bg px-3 py-2 text-[13px] hover:border-live"
          >
            <span className="inline-flex items-center gap-2 font-semibold text-live">
              <LiveDot />
              Running
            </span>
            <span className="font-semibold text-ink">{r.label ?? "Unlabelled run"}</span>
            <span className="font-mono text-[12.5px] text-ink-2">{shortId(r.trace_id)}</span>
            <MiniChain run={r} />
            <span className="text-ink-2">
              started <Time iso={r.started_at}>{time(r.started_at)} UTC</Time>
            </span>
            <span className="ml-auto text-ink-2">
              {r.steps.total} {r.steps.total === 1 ? "step" : "steps"} so far
            </span>
          </Link>
        </li>
      ))}
    </ul>
  );
}
