import type { Metadata } from "next";
import Link from "next/link";
import { notFound } from "next/navigation";
import { Suspense } from "react";
import { JsonDownloadButton } from "@/components/json-button";
import { IconInfo } from "@/components/icons";
import { EmptyState, PageHeader, PageSkeleton } from "@/components/page";
import { AgentCard, PermissionsMatrix } from "@/components/permissions/permissions-report";
import { WindowToggle } from "@/components/permissions/window-toggle";
import { api } from "@/lib/api/client";
import { day, time } from "@/lib/format";
import { one } from "@/lib/search-params";

export const metadata: Metadata = { title: "Permissions" };

export default function PermissionsPage({ params, searchParams }: PageProps<"/p/[project]/agents">) {
  return (
    <>
      <PageHeader
        title="Permissions"
        subtitle="What each agent was granted against what it used. ChainSight changes nothing: the suggested set is for a person to review and apply."
      />
      <Suspense fallback={<PageSkeleton rows={4} />}>
        <Permissions params={params} searchParams={searchParams} />
      </Suspense>
    </>
  );
}

async function Permissions({ params, searchParams }: Pick<PageProps<"/p/[project]/agents">, "params" | "searchParams">) {
  const [{ project }, sp] = await Promise.all([params, searchParams]);
  const window = one(sp.window) === "7d" ? "7d" : "30d";
  const [report, settings] = await Promise.all([api.getPermissions(project, window), api.getSettings(project)]);
  if (!report) notFound();
  const patterns = settings?.sensitive_scope_patterns ?? [];

  return (
    <>
      <div className="mb-4 flex flex-wrap items-center gap-x-6 gap-y-3">
        <WindowToggle value={window} />
        <p className="text-[12.5px] text-ink-3">
          Includes runs up to{" "}
          <time dateTime={report.generated_at}>
            {day(report.generated_at)} {time(report.generated_at, false)} UTC
          </time>
          , ruleset {report.ruleset_version}
        </p>
        <div className="ml-auto">
          <JsonDownloadButton filename={`chainsight-permissions-${project}-${window}.json`} data={report} label="Export Report" />
        </div>
      </div>

      {report.agents.length === 0 ? (
        <EmptyState
          title={`No agent activity in the last ${window === "7d" ? "7" : "30"} days`}
          description="Permission use is counted from tool records. Instrument the tool to see it here."
          action={
            <Link href={`/p/${project}/setup`} className="rounded-md bg-ink px-3 py-1.5 text-[13px] font-semibold text-paper">
              Go to setup
            </Link>
          }
        />
      ) : (
        <>
          <PermissionsMatrix report={report} patterns={patterns} />
          <aside className="mt-4 rounded-xl border border-rule bg-paper-2 p-4 text-ink-2" aria-labelledby="permissions-reading-title">
            <h2 id="permissions-reading-title" className="flex items-center gap-2 text-sm font-bold text-ink">
              <IconInfo size={16} className="shrink-0 text-link" />
              How to read this
            </h2>
            <ul className="mt-2 list-disc space-y-1 pl-5 text-sm leading-5">
              <li>Agents that act only with the signed-in user&apos;s token are not listed. Those scopes are the user&apos;s grant, not an agent grant.</li>
              <li>Suggestions narrow a grant to the scopes that tool records show were used.</li>
              <li>A scope needed only rarely may look unused if the observation window is short.</li>
            </ul>
          </aside>
          <div className="mt-6 grid gap-4 xl:grid-cols-2">
            {report.agents.map((a) => (
              <AgentCard key={a.agent} agent={a} project={project} patterns={patterns} />
            ))}
          </div>
        </>
      )}
    </>
  );
}
