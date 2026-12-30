import type { Metadata } from "next";
import Link from "next/link";
import { notFound } from "next/navigation";
import { Suspense } from "react";
import { JsonDownloadButton } from "@/components/json-button";
import { EmptyState, PageHeading, PageSkeleton } from "@/components/page";
import { AgentCard, PermissionsMatrix } from "@/components/permissions/permissions-report";
import { WindowToggle } from "@/components/permissions/window-toggle";
import { api } from "@/lib/api/client";
import { day, time } from "@/lib/format";
import { one } from "@/lib/search-params";

export const metadata: Metadata = { title: "Permissions" };

export default function PermissionsPage({ params, searchParams }: PageProps<"/p/[project]/agents">) {
  return (
    <>
      <PageHeading
        title="Permissions"
        lede="What each agent was granted against what it used. ChainSight changes nothing: the suggested set is for a person to review and apply."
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
          <JsonDownloadButton filename={`chainsight-permissions-${project}-${window}.json`} data={report} label="Export report (JSON)" />
        </div>
      </div>

      {report.agents.length === 0 ? (
        <EmptyState
          title={`No agent activity in the last ${window === "7d" ? "7" : "30"} days`}
          description="Runs are counted about 2 minutes after they settle, so reload if you have just sent some. If none appear, check that events arrive on the Setup page."
          action={
            <Link href={`/p/${project}/setup`} className="rounded-md bg-ink px-3 py-1.5 text-[13px] font-semibold text-paper">
              Go to setup
            </Link>
          }
        />
      ) : (
        <>
          <PermissionsMatrix report={report} patterns={patterns} />
          <div className="mt-6 grid gap-4 xl:grid-cols-2">
            {report.agents.map((a) => (
              <AgentCard key={a.agent} agent={a} project={project} patterns={patterns} />
            ))}
          </div>
          <p className="mt-6 max-w-[80ch] text-[12.5px] text-ink-3">
            An agent that acts only with the signed-in user&apos;s token is not listed: those scopes are the user&apos;s
            grant, not an agent grant. Suggestions narrow a grant to what tool records show was used; a scope needed only
            rarely may appear unused in a short window.
          </p>
        </>
      )}
    </>
  );
}
