import type { Metadata } from "next";
import Link from "next/link";
import { notFound } from "next/navigation";
import { Suspense } from "react";
import { LiveRefresh } from "@/components/live-refresh";
import { EmptyState, PageHeading, PageSkeleton } from "@/components/page";
import { LiveStrip, RunsTable } from "@/components/runs/runs-table";
import { RunsView } from "@/components/runs/runs-view";
import { api, API_MODE } from "@/lib/api/client";
import { parseRunsQuery } from "@/lib/search-params";

export const metadata: Metadata = { title: "Runs" };

export default function RunsPage({ params, searchParams }: PageProps<"/p/[project]/runs">) {
  return (
    <div className="runs-page">
      <PageHeading
        title="Runs"
        lede="Failed, unverified and flagged runs come first. Open one to see where authority changed and what the tool really recorded."
      />
      <Suspense fallback={<PageSkeleton />}>
        <Runs params={params} searchParams={searchParams} />
      </Suspense>
    </div>
  );
}

async function Runs({ params, searchParams }: Pick<PageProps<"/p/[project]/runs">, "params" | "searchParams">) {
  const [{ project }, sp] = await Promise.all([params, searchParams]);
  const query = parseRunsQuery(sp);
  const [page, live] = await Promise.all([
    api.listRuns(project, { ...query, limit: 200 }),
    query.status === "running" ? null : api.listRuns(project, { status: "running", limit: 5 }),
  ]);
  if (!page) notFound();

  const total = Object.values(page.counts).reduce((a, b) => a + b, 0);
  if (total === 0 && !query.q && !query.finding && !query.status) {
    return (
      <EmptyState
        title="No runs yet"
        description="Runs appear here once an instrumented agent handles its first request."
        action={
          <Link href={`/p/${project}/setup`} className="rounded-md bg-ink px-3 py-1.5 text-[13px] font-semibold text-paper">
            Set up instrumentation
          </Link>
        }
      />
    );
  }

  const anyRunning = (live?.items.length ?? 0) > 0 || page.items.some((r) => r.status === "running");
  return (
    <RunsView query={query} counts={page.counts} shown={page.items.length}>
      <LiveRefresh active={API_MODE === "live" && anyRunning} doneMessage="No runs are running now." />
      <LiveStrip project={project} runs={live?.items ?? []} />
      {page.items.length ? (
        <RunsTable project={project} runs={page.items} finding={query.finding} />
      ) : (
        <EmptyState title="No runs match these filters" description="Try another status or finding, or clear the search." />
      )}
    </RunsView>
  );
}
