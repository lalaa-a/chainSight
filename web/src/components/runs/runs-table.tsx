"use client";

import Link from "next/link";
import { useEffect, useMemo, useState } from "react";
import type { RunFinding, RunListItem, RunSummary, Severity } from "@/lib/api/types";
import { FINDING_TYPES, isFindingCode, type FindingCode } from "@/lib/findings";
import { day, duration, shortId, time } from "@/lib/format";
import { cx } from "@/lib/cx";
import { IconChevronRight } from "../icons";
import { LiveDot, RunStatusBadge, SeverityBadge, Time } from "../marks";
import { MiniChain } from "./mini-chain";
import { StepBar } from "./step-bar";

const th = "px-3 py-2 text-left text-[12px] font-semibold text-ink-3";
const PAGE_SIZE = 20;

type SortKey = "status" | "run" | "findings" | "started" | "duration";
type Sort = { key: SortKey | null; dir: "asc" | "desc" };

const STATUS_RANK: Record<RunSummary["status"], number> = {
  failed: 0,
  unverified: 1,
  flagged: 2,
  running: 3,
  verified: 4,
};

const FINDING_RANK: Record<Severity, number> = { high: 4, medium: 3, low: 2 };

function severityOf(finding: RunFinding) {
  return finding.severity ?? (isFindingCode(finding.code) ? FINDING_TYPES[finding.code].severity : undefined);
}

function findingRank(finding: RunFinding) {
  const severity = severityOf(finding);
  return severity ? FINDING_RANK[severity] : 1;
}

function findingsFor(run: RunListItem) {
  // Older live responses carry only the top finding.
  return run.finding_items ?? (run.top_finding ? [run.top_finding] : []);
}

function highestRank(run: RunListItem) {
  if (run.status === "running") return 0;
  const { high, medium, low } = run.findings;
  const countedRank = high ? FINDING_RANK.high : medium ? FINDING_RANK.medium : low ? FINDING_RANK.low : 1;
  return findingsFor(run).reduce((rank, item) => Math.max(rank, findingRank(item)), countedRank);
}
const runLabel = (r: RunSummary) => r.label ?? r.entry_operation ?? "Unlabelled run";

function compare(a: RunListItem, b: RunListItem, key: SortKey): number {
  switch (key) {
    case "status":
      return STATUS_RANK[a.status] - STATUS_RANK[b.status];
    case "run":
      return runLabel(a).localeCompare(runLabel(b));
    case "findings":
      return highestRank(a) - highestRank(b);
    case "started":
      return a.started_at.localeCompare(b.started_at);
    case "duration":
      return (a.duration_ms ?? Number.MAX_SAFE_INTEGER) - (b.duration_ms ?? Number.MAX_SAFE_INTEGER);
  }
}

function SortHeader({
  label,
  sortKey,
  sort,
  onSort,
  className,
}: {
  label: string;
  sortKey: SortKey;
  sort: Sort;
  onSort: (key: SortKey) => void;
  className?: string;
}) {
  const active = sort.key === sortKey;
  return (
    <th scope="col" aria-sort={active ? (sort.dir === "asc" ? "ascending" : "descending") : "none"} className={cx(th, className)}>
      <button
        type="button"
        onClick={() => onSort(sortKey)}
        className="inline-flex items-center gap-1 rounded font-semibold hover:text-ink"
      >
        {label}
        <span aria-hidden className="text-[10px]">
          {active ? (sort.dir === "asc" ? "▲" : "▼") : "↕"}
        </span>
      </button>
    </th>
  );
}

export function RunsTable({ project, runs, finding }: {
  project: string;
  runs: RunListItem[];
  finding?: FindingCode;
}) {
  const [sort, setSort] = useState<Sort>({ key: null, dir: "asc" });
  const [page, setPage] = useState(0);

  const sorted = useMemo(() => {
    if (!sort.key) return runs;
    const { key, dir } = sort;
    const direction = dir === "asc" ? 1 : -1;
    return [...runs].sort((a, b) => (
      compare(a, b, key) * direction || (key === "findings" ? Date.parse(b.started_at) - Date.parse(a.started_at) : 0)
    ));
  }, [runs, sort]);

  const pages = Math.max(1, Math.ceil(sorted.length / PAGE_SIZE));
  const current = Math.min(page, pages - 1);
  const start = current * PAGE_SIZE;
  const shown = sorted.slice(start, start + PAGE_SIZE);
  const first = sorted.length ? start + 1 : 0;
  const last = Math.min(start + PAGE_SIZE, sorted.length);

  function onSort(key: SortKey) {
    setPage(0);
    setSort((s) => ({ key, dir: key === "findings" || (s.key === key && s.dir === "asc") ? "desc" : "asc" }));
  }

  return (
    <div className="overflow-hidden rounded-xl border border-rule bg-paper md:flex md:min-h-0 md:flex-1 md:flex-col">
      <div
        role="region"
        aria-label="Runs table"
        tabIndex={0}
        className="overflow-x-auto focus-visible:-outline-offset-2 md:min-h-0 md:flex-1 md:overflow-y-auto md:overscroll-contain md:[scroll-padding-top:2.5rem] md:[scrollbar-gutter:stable]"
      >
        <table className="w-full min-w-[920px] border-separate border-spacing-0">
          <caption className="sr-only">Runs, most urgent first. Each row opens the run. Column headers sort the list.</caption>
          <thead className="bg-paper md:sticky md:top-0 md:z-[1] [&_th]:border-b [&_th]:border-rule">
            <tr>
              <SortHeader label="Status" sortKey="status" sort={sort} onSort={onSort} />
              <SortHeader label="Run" sortKey="run" sort={sort} onSort={onSort} />
              <th scope="col" className={th}>Chain</th>
              <th scope="col" className={th}>Steps</th>
              <SortHeader label="Findings" sortKey="findings" sort={sort} onSort={onSort} />
              <SortHeader label="Started (UTC)" sortKey="started" sort={sort} onSort={onSort} />
              <SortHeader label="Took" sortKey="duration" sort={sort} onSort={onSort} className="text-right" />
              <th scope="col" className="w-8 px-2 py-2">
                <span className="sr-only">Open</span>
              </th>
            </tr>
          </thead>
          <tbody>
            {shown.map((r) => (
              <RunRow key={r.trace_id} project={project} run={r} finding={finding} />
            ))}
          </tbody>
        </table>
      </div>
      {sorted.length > PAGE_SIZE && (
        <div className="flex shrink-0 flex-wrap items-center justify-between gap-3 border-t border-rule px-3 py-2">
          <p aria-live="polite" className="text-[12.5px] text-ink-3">
            Showing {first}–{last} of {sorted.length} runs
          </p>
          <div className="flex items-center gap-1.5">
            <button
              type="button"
              onClick={() => setPage(current - 1)}
              disabled={current === 0}
              className="rounded-md border border-rule px-2.5 py-1 text-[12.5px] font-semibold text-ink-2 hover:text-ink disabled:opacity-50"
            >
              Previous
            </button>
            <span className="px-1 text-[12.5px] text-ink-3">
              Page {current + 1} of {pages}
            </span>
            <button
              type="button"
              onClick={() => setPage(current + 1)}
              disabled={current >= pages - 1}
              className="rounded-md border border-rule px-2.5 py-1 text-[12.5px] font-semibold text-ink-2 hover:text-ink disabled:opacity-50"
            >
              Next
            </button>
          </div>
        </div>
      )}
    </div>
  );
}

function findingLabel(code: string) {
  return isFindingCode(code) ? FINDING_TYPES[code].label : code;
}

function FindingsCell({ run, finding, href }: { run: RunListItem; finding?: FindingCode; href: string }) {
  const all = findingsFor(run);
  const unknown = [...new Set(all.map(({ code }) => code).filter((code) => !isFindingCode(code)))].join(", ");
  useEffect(() => {
    if (unknown) console.warn("Unknown Runs finding code:", unknown);
  }, [unknown]);

  if (run.status === "running") {
    return <span className="italic text-ink-3" aria-label="Findings pending until the run settles">Pending</span>;
  }

  const ranked = [...all].sort((a, b) => findingRank(b) - findingRank(a));
  const primary = finding ? ranked.find(({ code }) => code === finding) : ranked[0];
  if (!primary) return <span className="text-ink-3" aria-label="No findings">–</span>;

  const severity = severityOf(primary);
  const others = ranked.filter((item) => item !== primary);
  const tooltip = others.map((item) => `${findingLabel(item.code)}: ${item.title}`).join("\n");
  const toolNames = new Set([...run.tools, run.entry_operation]);
  const parts = primary.title.split(/([\w-]+(?:\.[\w-]+)*)/);

  // Sit above the row's stretched link so the detail and chip can expose their own tooltips.
  return (
    <Link href={href} tabIndex={-1} className="relative flex min-w-0 items-center gap-2 text-[13px]">
      <span className="flex w-[72px] shrink-0 [&>span]:w-full">
        {severity && <SeverityBadge severity={severity} />}
      </span>
      <span
        className={cx(
          "shrink-0 font-medium",
          isFindingCode(primary.code) ? "text-ink" : "max-w-24 truncate rounded bg-unk-bg px-1.5 text-unk",
        )}
        title={findingLabel(primary.code)}
      >
        {findingLabel(primary.code)}
      </span>
      <span className="min-w-0 flex-1 truncate text-ink-2" title={primary.title}>
        {parts.map((part, index) => toolNames.has(part) ? <code key={index} className="font-mono">{part}</code> : part)}
      </span>
      {others.length > 0 && (
        <span className="shrink-0 rounded bg-unk-bg px-1.5 text-unk" title={tooltip}>
          <span aria-hidden="true">+{others.length}</span>
          <span className="sr-only">{tooltip}</span>
        </span>
      )}
    </Link>
  );
}

function RunRow({ project, run: r, finding }: { project: string; run: RunListItem; finding?: FindingCode }) {
  const href = `/p/${project}/runs/${r.trace_id}`;
  const running = r.status === "running";
  return (
    <tr className="relative align-top hover:bg-paper-2 focus-within:bg-paper-2 [&:not(:last-child)>td]:border-b [&:not(:last-child)>td]:border-rule-2">
      <td className="px-3 py-3">
        <RunStatusBadge status={r.status} provisional={!r.settled && !running} />
      </td>
      <td className="min-w-[220px] max-w-[280px] px-3 py-3">
        <Link
          href={href}
          title={runLabel(r)}
          className="font-semibold text-ink outline-none after:absolute after:inset-0 after:content-[''] hover:underline focus-visible:after:rounded-sm focus-visible:after:outline-2 focus-visible:after:-outline-offset-2 focus-visible:after:outline-link"
        >
          {runLabel(r)}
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
        <FindingsCell run={r} finding={finding} href={href} />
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
      <td className="px-2 py-3 text-right text-ink-3" aria-hidden>
        <IconChevronRight size={16} />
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
