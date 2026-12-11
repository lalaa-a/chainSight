"use client";

import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import type { ProjectSummary } from "@/lib/api/types";
import { RUN_STATUSES, RUN_STATUS_LABEL } from "@/lib/labels";
import { RunStatusBadge } from "./marks";

const guideKey = "chainsight.projects.guideSeen.v1";
function attentionCount({ status_counts: counts }: ProjectSummary) {
  return counts.failed + counts.unverified + counts.flagged;
}

function ProjectGuide() {
  const ref = useRef<HTMLDetailsElement>(null);
  useEffect(() => {
    try {
      if (!localStorage.getItem(guideKey) && ref.current) {
        ref.current.open = true;
        localStorage.setItem(guideKey, "1");
      }
    } catch { /* The guide remains available without browser storage. */ }
  }, []);
  return (
    <details ref={ref} className="mb-5 rounded-lg border border-rule bg-paper px-4 py-3">
      <summary className="cursor-pointer font-semibold">Help: reading this dashboard</summary>
      <div className="mt-3 max-w-3xl space-y-2 text-sm text-ink-2">
        <p>Choose a project to see its runs, or choose a status to open only those runs. Open a run to compare what an agent claimed with what its tool recorded.</p>
        <p><strong>Needs attention</strong> includes Failed (a failure or contradicted claim), Unverified (not enough evidence), and Flagged (a finding to review).</p>
        <p><strong>Running</strong> means the run is still in progress. <strong>Verified</strong> means the evidence supports the result, not necessarily that an action succeeded.</p>
        <button type="button" className="text-link underline" onClick={() => {
          if (ref.current) { ref.current.open = false; ref.current.querySelector("summary")?.focus(); }
        }}>Close guide</button>
      </div>
    </details>
  );
}

export function ProjectDirectory({ projects }: { projects: ProjectSummary[] }) {
  const [query, setQuery] = useState("");
  const [attentionOnly, setAttentionOnly] = useState(false);
  const needle = query.trim().toLowerCase();
  const matches = projects.filter((p) =>
    (!attentionOnly || attentionCount(p) > 0) &&
    (p.name.toLowerCase().includes(needle) || p.slug.toLowerCase().includes(needle)),
  );
  return (
    <>
      <ProjectGuide />
      <div className="mb-3 flex flex-wrap items-end gap-4">
        <label className="grid gap-1 text-sm font-semibold">
          Search projects
          <input type="search" value={query} onChange={(e) => setQuery(e.target.value)}
            placeholder="Project name or slug" className="rounded-md border border-rule bg-paper px-3 py-2 font-normal" />
        </label>
        <label className="flex items-center gap-2 py-2 text-sm">
          <input type="checkbox" checked={attentionOnly} onChange={(e) => setAttentionOnly(e.target.checked)} /> Needs attention
        </label>
      </div>
      <p role="status" className="mb-3 text-sm text-ink-2">{matches.length} of {projects.length} projects</p>
      {matches.length === 0 && <p>No projects match. <button className="text-link underline" onClick={() => { setQuery(""); setAttentionOnly(false); }}>Clear filters</button></p>}
      <ul className="grid gap-4 md:grid-cols-2">
        {matches.map((p) => {
          const path = "/p/" + encodeURIComponent(p.slug) + "/runs";
          const count = attentionCount(p);
          return (
            <li key={p.slug} className="rounded-xl border border-rule bg-paper p-5">
              <h2 className="text-lg font-bold"><Link className="hover:underline" href={path}>{p.name}</Link></h2>
              <p className="font-mono text-xs text-ink-3">{p.slug}</p>
              <p className="mt-3 text-sm">{p.runs_7d} {p.runs_7d === 1 ? "run" : "runs"} in the last 7 days · <strong>Needs attention: {count}</strong></p>
              <div className="mt-2 flex flex-wrap gap-2">
                {RUN_STATUSES.filter((s) => p.status_counts[s] > 0).map((s) => (
                  <Link key={s} href={path + "?status=" + s} aria-label={p.name + ": " + p.status_counts[s] + " " + RUN_STATUS_LABEL[s] + (p.status_counts[s] === 1 ? " run" : " runs")}
                    className="inline-flex items-center gap-1 rounded py-1 text-sm hover:underline">
                    <RunStatusBadge status={s} /> {p.status_counts[s]}
                  </Link>
                ))}
              </div>
            </li>
          );
        })}
      </ul>
    </>
  );
}
