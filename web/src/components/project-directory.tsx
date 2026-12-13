"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import type { ProjectSummary } from "@/lib/api/types";
import { RUN_STATUSES, RUN_STATUS_LABEL } from "@/lib/labels";
import { IconCheck, IconSearch, IconX } from "./icons";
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
        <p><strong>Needs Attention</strong> includes Failed (a failure or contradicted claim), Unverified (not enough evidence), and Flagged (a finding to review).</p>
        <p><strong>Running</strong> means the run is still in progress. <strong>Verified</strong> means the evidence supports the result, not necessarily that an action succeeded.</p>
        <button
          type="button"
          className="inline-flex min-h-9 items-center rounded-md border border-rule bg-paper px-3 py-1.5 text-[13px] font-semibold text-ink-2 hover:border-bad hover:bg-bad-bg hover:text-bad"
          onClick={() => {
            if (ref.current) { ref.current.open = false; ref.current.querySelector("summary")?.focus(); }
          }}
        >
          Close guide
        </button>
      </div>
    </details>
  );
}

export function ProjectDirectory({ projects }: { projects: ProjectSummary[] }) {
  const params = useSearchParams();
  const appliedQuery = params.get("q") ?? "";
  const [draft, setDraft] = useState<{ base: string; text: string } | null>(null);
  if (draft && draft.base !== appliedQuery) setDraft(null);
  const query = draft?.base === appliedQuery ? draft.text : appliedQuery;
  const attentionOnly = params.get("attention") === "1";
  const attentionProjects = projects.filter((project) => attentionCount(project) > 0).length;
  const searchRef = useRef<HTMLInputElement>(null);
  const debounce = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);

  useEffect(() => {
    function focusSearch(event: KeyboardEvent) {
      if (event.key !== "/" || event.altKey || event.ctrlKey || event.metaKey || event.isComposing || event.defaultPrevented) return;
      const target = event.target;
      if (target instanceof HTMLElement && (target.isContentEditable || target.closest("input, textarea, select, [role='textbox']"))) return;
      event.preventDefault();
      searchRef.current?.focus();
    }

    function restoreSearch() {
      clearTimeout(debounce.current);
      setDraft(null);
    }

    window.addEventListener("keydown", focusSearch);
    window.addEventListener("popstate", restoreSearch);
    return () => {
      clearTimeout(debounce.current);
      window.removeEventListener("keydown", focusSearch);
      window.removeEventListener("popstate", restoreSearch);
    };
  }, []);

  function replaceFilters(values: { q?: string; attention?: string }) {
    const url = new URL(window.location.href);
    for (const [key, value] of Object.entries(values)) {
      if (value) url.searchParams.set(key, value);
      else url.searchParams.delete(key);
    }
    if (url.href !== window.location.href) window.history.replaceState(null, "", url);
  }

  function changeQuery(text: string) {
    clearTimeout(debounce.current);
    setDraft({ base: appliedQuery, text });
    debounce.current = setTimeout(() => replaceFilters({ q: text }), 150);
  }

  function clearSearch(clearAttention = false) {
    clearTimeout(debounce.current);
    searchRef.current?.focus();
    setDraft({ base: appliedQuery, text: "" });
    replaceFilters(clearAttention ? { q: "", attention: "" } : { q: "" });
  }

  const needle = appliedQuery.trim().toLowerCase();
  const matches = projects.filter((p) =>
    (!attentionOnly || attentionCount(p) > 0) &&
    (p.name.toLowerCase().includes(needle) || p.slug.toLowerCase().includes(needle)),
  );
  return (
    <>
      <ProjectGuide />
      <div role="group" aria-label="Project filters" className="mb-3 flex flex-wrap items-center gap-3 sm:flex-nowrap">
        <div className="relative w-full sm:min-w-0 sm:max-w-[360px] sm:flex-1">
          <label htmlFor="project-search" className="sr-only">Search projects</label>
          <IconSearch size={16} className="pointer-events-none absolute top-1/2 left-3 -translate-y-1/2 text-ink-3" />
          <input
            ref={searchRef}
            id="project-search"
            type="search"
            value={query}
            onChange={(event) => changeQuery(event.target.value)}
            onKeyDown={(event) => {
              if (event.key === "Escape" && !event.nativeEvent.isComposing) {
                event.preventDefault();
                clearSearch();
              }
            }}
            aria-keyshortcuts="/"
            placeholder="Search by name or slug"
            className="h-9 w-full rounded-md border border-ink-3 bg-paper pr-10 pl-9 text-sm text-ink placeholder:text-ink-3 [&::-webkit-search-cancel-button]:appearance-none"
          />
          {query && (
            <button
              type="button"
              aria-label="Clear project search"
              onClick={() => clearSearch()}
              className="absolute top-1 right-1 grid size-7 place-items-center rounded text-ink-2 hover:bg-paper-2 hover:text-ink"
            >
              <IconX size={16} />
            </button>
          )}
        </div>
        <button
          type="button"
          aria-pressed={attentionOnly}
          aria-disabled={attentionProjects === 0}
          disabled={attentionProjects === 0}
          onClick={() => replaceFilters({ attention: attentionOnly ? "" : "1" })}
          className={`inline-flex h-9 shrink-0 items-center gap-1.5 rounded-md border px-3 text-sm font-semibold disabled:opacity-50 ${
            attentionOnly ? "border-ink bg-ink text-paper" : "border-ink-3 bg-paper text-ink hover:bg-paper-2"
          }`}
        >
          {attentionOnly && <IconCheck size={16} />}
          Needs Attention{attentionProjects > 0 ? ` (${attentionProjects})` : ""}
        </button>
        <p role="status" aria-live="polite" className="ml-auto text-right text-sm text-ink-2">
          {matches.length} of {projects.length} projects
        </p>
      </div>
      <ul className="grid gap-4 md:grid-cols-2">
        {matches.length === 0 && (
          <li className="col-span-full rounded-xl border border-dashed border-rule bg-paper px-6 py-8 text-center">
            <p className="text-sm font-semibold">No projects match your filters.</p>
            <button
              type="button"
              onClick={() => clearSearch(true)}
              className="mt-3 min-h-9 rounded-md border border-ink-3 px-3 text-sm font-semibold hover:bg-paper-2"
            >
              Clear filters
            </button>
          </li>
        )}
        {matches.map((p) => {
          const path = "/p/" + encodeURIComponent(p.slug) + "/runs";
          const count = attentionCount(p);
          return (
            <li key={p.slug}>
              <Link
                href={path}
                className="group flex h-full flex-col rounded-xl border border-rule bg-paper p-5 hover:border-ink-3 focus-visible:border-link"
              >
                <h2 className="text-lg font-bold text-ink group-hover:underline">{p.name}</h2>
                <p className="font-mono text-xs text-ink-3">{p.slug}</p>
                <p className="mt-3 text-sm text-ink-2">
                  {p.runs_7d} {p.runs_7d === 1 ? "run" : "runs"} in the last 7 days · <strong className="text-ink">Needs Attention: {count}</strong>
                </p>
                <div className="mt-3 grid grid-cols-2 gap-1.5 sm:grid-cols-3">
                  {RUN_STATUSES.map((s) => (
                    <span
                      key={s}
                      className="inline-flex min-w-0 items-center gap-1.5 whitespace-nowrap rounded-md border border-rule-2 px-2 py-1 text-[12.5px]"
                    >
                      <RunStatusBadge status={s} />
                      <span className="font-semibold text-ink">{p.status_counts[s]}</span>
                      <span className="sr-only">{RUN_STATUS_LABEL[s]} runs</span>
                    </span>
                  ))}
                </div>
              </Link>
            </li>
          );
        })}
      </ul>
    </>
  );
}
