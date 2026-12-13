import type { Metadata } from "next";
import { notFound } from "next/navigation";
import { Suspense } from "react";
import { LiveRefresh } from "@/components/live-refresh";
import { Card, EmptyState, Section, Skeleton } from "@/components/page";
import { AuthorityMap } from "@/components/run/authority-map";
import { FindingList } from "@/components/run/findings";
import { RunDrawers } from "@/components/run/run-drawers";
import { RunHeader, SummaryBanner } from "@/components/run/run-header";
import { StepsTable } from "@/components/run/steps-table";
import { api, API_MODE, sampleParams } from "@/lib/api/client";
import type { HopDetail, StepDetail } from "@/lib/api/types";
import { buildAuthorityMap } from "@/lib/authority-map";

export async function generateStaticParams() {
  return sampleParams.traceIds();
}

export const metadata: Metadata = { title: "Run" };

export default function RunPage({ params }: PageProps<"/p/[project]/runs/[traceId]">) {
  return (
    <Suspense fallback={<RunSkeleton />}>
      <Run params={params} />
    </Suspense>
  );
}

async function Run({ params }: Pick<PageProps<"/p/[project]/runs/[traceId]">, "params">) {
  const { project, traceId } = await params;
  const detail = await api.getRun(project, traceId);
  if (!detail) notFound();

  const [hops, steps, settings] = await Promise.all([
    Promise.all(detail.hops.map((h) => api.getHop(project, traceId, h.hop_id))),
    Promise.all(detail.steps.map((s) => api.getStep(project, traceId, s.step_id))),
    api.getSettings(project),
  ]);
  const hopDetails = hops.filter((h): h is HopDetail => h !== null);
  const stepDetails = steps.filter((s): s is StepDetail => s !== null);
  const hopByStep = Object.fromEntries(detail.steps.map((s) => [s.step_id, s.hop_id]));
  const model = buildAuthorityMap(detail, stepDetails, settings?.sensitive_scope_patterns ?? []);

  const r = detail.run;
  const running = r.status === "running";
  const provisional = !r.settled && !running;
  const gap = r.telemetry_gaps.length > 0;

  return (
    <>
      {/* Until the run settles its verdicts can change; the sample data never does. */}
      <LiveRefresh active={API_MODE === "live" && !r.settled} doneMessage={`Run settled: ${r.status.replaceAll("_", " ")}`} />
      <RunHeader project={project} detail={detail} hops={hopDetails} steps={stepDetails} />
      <SummaryBanner detail={detail} />

      <Section
        id="authority"
        title="Authority"
        className="[&_h2+p]:max-w-[70ch]"
        description="Each line is a scope. Follow it from the user through every agent to the tool."
      >
        <Card className="px-4 pb-4 pt-5">
          <Suspense fallback={<Skeleton className="h-80 w-full" />}>
            <AuthorityMap model={model} running={running} />
          </Suspense>
        </Card>
      </Section>

      <Section id="steps" title="Steps" description="Every tool operation: what the agent said, and what the tool recorded.">
        {detail.steps.length ? (
          <StepsTable steps={detail.steps} running={running} provisional={provisional} gap={gap} />
        ) : (
          <EmptyState
            title="No tool calls were recorded for this run"
            description="That absence is itself evidence: any claim of work done here has no tool record behind it."
          />
        )}
      </Section>

      <Section id="findings" title={`Findings (${detail.findings.length})`}>
        {detail.findings.length ? (
          <FindingList findings={detail.findings} hopByStep={hopByStep} />
        ) : (
          <p className="rounded-xl border border-rule bg-paper px-4 py-3 text-[13.5px] text-ink-2">
            {running ? "Findings appear when the run settles." : "No findings: every rule passed for this run."}
          </p>
        )}
      </Section>

      {/* Reads ?hop= / ?step= on the client, so it gets its own boundary and the page stays static. */}
      <Suspense fallback={null}>
        <RunDrawers
          hops={hopDetails}
          steps={stepDetails}
          findings={detail.findings}
          gap={gap}
          running={running}
          provisional={provisional}
        />
      </Suspense>
    </>
  );
}

function RunSkeleton() {
  return (
    <div aria-busy="true" aria-label="Loading the run">
      <Skeleton className="h-5 w-20" />
      <Skeleton className="mt-3 h-8 w-72" />
      <Skeleton className="mt-4 h-10 w-full max-w-3xl" />
      <Skeleton className="mt-6 h-14 w-full" />
      <Skeleton className="mt-8 h-80 w-full" />
    </div>
  );
}
