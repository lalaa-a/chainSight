"use client";

import { usePathname, useRouter } from "next/navigation";
import { useEffect, useRef, useState, useTransition, type KeyboardEvent, type ReactNode } from "react";
import type { RunsQuery, RunStatus } from "@/lib/api/types";
import { cx } from "@/lib/cx";
import { FINDING_TYPES, isFindingCode } from "@/lib/findings";
import { RUN_STATUSES, RUN_STATUS_LABEL } from "@/lib/labels";
import { IconSearch } from "../icons";

type Tab = RunStatus | "all";
const TABS: Tab[] = ["all", ...RUN_STATUSES];

/**
 * Filters for the runs list. State lives in the URL; the server re-renders the
 * table (children) with RunsQuery, as the live API will.
 */
export function RunsView({
  query,
  counts,
  shown,
  children,
}: {
  query: RunsQuery;
  counts: Record<RunStatus, number>;
  shown: number;
  children: ReactNode;
}) {
  const router = useRouter();
  const pathname = usePathname();
  const [pending, startTransition] = useTransition();
  const urlQ = query.q ?? "";
  const [q, setQ] = useState(urlQ);
  // The search box follows the URL when something else changes it (the top-bar
  // trace search, the Runs nav link), but not when the change echoes our own typing.
  const [seenUrlQ, setSeenUrlQ] = useState(urlQ);
  const [sentQ, setSentQ] = useState(urlQ);
  if (urlQ !== seenUrlQ) {
    setSeenUrlQ(urlQ);
    if (urlQ !== sentQ) {
      setQ(urlQ);
      setSentQ(urlQ);
    }
  }
  const debounce = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);
  const searchRef = useRef<HTMLInputElement>(null);
  const tabRefs = useRef<(HTMLButtonElement | null)[]>([]);

  // "/" focuses the run search, unless the user is already typing in a field.
  useEffect(() => {
    function onKeyDown(e: globalThis.KeyboardEvent) {
      if (e.key !== "/" || e.metaKey || e.ctrlKey || e.altKey) return;
      const target = e.target as HTMLElement | null;
      if (target?.closest("input, textarea, select, [contenteditable='true']")) return;
      e.preventDefault();
      searchRef.current?.focus();
    }
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, []);
  const total = Object.values(counts).reduce((a, b) => a + b, 0);
  const active: Tab = query.status ?? "all";

  /**
   * Applies `next` to the URL as it is now, not to the query this render saw,
   * so a debounced search cannot undo a filter chosen meanwhile. The text in
   * the search box always goes with it, so a pending search is never lost.
   */
  function navigate(next: Partial<RunsQuery>, typed = q) {
    clearTimeout(debounce.current);
    const params = new URLSearchParams(window.location.search);
    const put = (key: string, value: string | undefined) => (value ? params.set(key, value) : params.delete(key));
    if ("status" in next) put("status", next.status);
    if ("finding" in next) put("finding", next.finding);
    if ("sort" in next) put("sort", next.sort === "attention" ? undefined : next.sort);
    const nextQ = ("q" in next ? next.q : typed.trim()) ?? "";
    put("q", nextQ);
    setSentQ(nextQ);
    const qs = params.toString();
    startTransition(() => router.replace(qs ? `${pathname}?${qs}` : pathname, { scroll: false }));
  }

  function selectTab(tab: Tab) {
    navigate({ status: tab === "all" ? undefined : tab });
  }

  function onTabKey(e: KeyboardEvent<HTMLButtonElement>, index: number) {
    const delta = e.key === "ArrowRight" ? 1 : e.key === "ArrowLeft" ? -1 : 0;
    const target = e.key === "Home" ? 0 : e.key === "End" ? TABS.length - 1 : (index + delta + TABS.length) % TABS.length;
    if (!delta && e.key !== "Home" && e.key !== "End") return;
    e.preventDefault();
    tabRefs.current[target]?.focus();
    selectTab(TABS[target]);
  }

  const filtered = Boolean(query.status || query.finding || query.q);

  return (
    <div className="runs-view">
      <div className="flex flex-wrap items-center gap-x-6 gap-y-3">
        <div role="tablist" aria-label="Run status" className="flex flex-wrap gap-1 rounded-lg border border-rule bg-paper p-1">
          {TABS.map((tab, i) => {
            const selected = tab === active;
            const n = tab === "all" ? total : counts[tab];
            return (
              <button
                key={tab}
                ref={(el) => {
                  tabRefs.current[i] = el;
                }}
                id={`tab-${tab}`}
                type="button"
                role="tab"
                aria-selected={selected}
                aria-controls="runs-panel"
                tabIndex={selected ? 0 : -1}
                onClick={() => selectTab(tab)}
                onKeyDown={(e) => onTabKey(e, i)}
                className={cx(
                  "rounded-md px-2.5 py-1 text-[13px] font-semibold",
                  selected ? "bg-ink text-paper" : "text-ink-2 hover:bg-paper-2 hover:text-ink",
                )}
              >
                {tab === "all" ? "All" : RUN_STATUS_LABEL[tab]}{" "}
                <span className={cx("font-normal", selected ? "text-paper/80" : "text-ink-3")}>{n}</span>
              </button>
            );
          })}
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <label htmlFor="runs-q" className="flex items-center gap-1.5 text-[13px] text-ink-2">
            Search
            <span className="relative inline-flex">
              <IconSearch size={14} className="pointer-events-none absolute left-2.5 top-1/2 -translate-y-1/2 text-ink-3" />
              <input
                ref={searchRef}
                id="runs-q"
                type="search"
                value={q}
                placeholder="Label or trace id"
                title="Press / to focus search"
                aria-keyshortcuts="/"
                autoComplete="off"
                spellCheck={false}
                onChange={(e) => {
                  const v = e.target.value;
                  setQ(v);
                  clearTimeout(debounce.current);
                  debounce.current = setTimeout(() => navigate({ q: v.trim() }), 250);
                }}
                className="w-60 rounded-md border border-rule bg-paper py-1.5 pl-8 pr-2 text-[13px] text-ink placeholder:text-ink-3"
              />
            </span>
          </label>
          <label className="flex items-center gap-1.5 text-[13px] text-ink-2">
            Finding
            <select
              value={query.finding ?? ""}
              onChange={(e) => {
                const code = e.target.value;
                navigate({ finding: isFindingCode(code) ? code : undefined });
              }}
              className="rounded-md border border-rule bg-paper px-2 py-1.5 text-[13px] text-ink"
            >
              <option value="">Any</option>
              {Object.entries(FINDING_TYPES).map(([code, { label }]) => (
                <option key={code} value={code}>
                  {label}
                </option>
              ))}
            </select>
          </label>
          <label className="flex items-center gap-1.5 text-[13px] text-ink-2">
            Order
            <select
              value={query.sort ?? "attention"}
              onChange={(e) => navigate({ sort: e.target.value as RunsQuery["sort"] })}
              className="rounded-md border border-rule bg-paper px-2 py-1.5 text-[13px] text-ink"
            >
              <option value="attention">Needs Attention first</option>
              <option value="newest">Newest first</option>
            </select>
          </label>
          <button
            type="button"
            disabled={!filtered}
            onClick={() => {
              setQ("");
              navigate({ status: undefined, finding: undefined, q: undefined });
            }}
            className="rounded-md px-2 py-1.5 text-[13px] font-semibold text-link hover:underline disabled:cursor-default disabled:text-ink-3 disabled:no-underline"
          >
            Clear filters
          </button>
        </div>
      </div>

      <p aria-live="polite" aria-atomic="true" className="mb-3 mt-3 flex h-5 items-center text-[12.5px] text-ink-3">
        {shown} {shown === 1 ? "run" : "runs"}
        {filtered ? " match" : ""}
        {pending ? ", updating" : ""}
      </p>

      <div
        role="tabpanel"
        id="runs-panel"
        aria-labelledby={`tab-${active}`}
        aria-busy={pending}
        className={cx("runs-results transition-opacity", pending && "opacity-60")}
      >
        {children}
      </div>
    </div>
  );
}
