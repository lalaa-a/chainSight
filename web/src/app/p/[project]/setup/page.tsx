import type { Metadata } from "next";
import Link from "next/link";
import { ProjectNotFound } from "@/components/not-found";
import { Suspense, type ReactNode } from "react";
import { CopyButton } from "@/components/copy-button";
import { IconAlert, IconCheck } from "@/components/icons";
import { PageHeading, PageSkeleton } from "@/components/page";
import { NewKeyForm } from "@/components/settings/new-key-form";
import { CodeBlock, SnippetTabs } from "@/components/setup/snippet-tabs";
import { LiveRefresh } from "@/components/live-refresh";
import { api, API_MODE } from "@/lib/api/client";
import type { ApiKey } from "@/lib/api/types";
import { cx } from "@/lib/cx";
import { day, time } from "@/lib/format";

export const metadata: Metadata = { title: "Setup" };

export default function SetupPage({ params }: PageProps<"/p/[project]/setup">) {
  return (
    <>
      <PageHeading
        title="Set up ChainSight"
        lede="Two lines in each agent and one middleware in the tool. Events carry metadata and hashes only, never prompts, payloads or tokens."
      />
      <Suspense fallback={<PageSkeleton rows={5} />}>
        <Setup params={params} />
      </Suspense>
    </>
  );
}

function Step({ n, title, done, children }: { n: number; title: string; done?: boolean; children: ReactNode }) {
  return (
    <li className="grid grid-cols-[32px_1fr] gap-x-4 rounded-xl border border-rule bg-paper p-5">
      <span
        className={cx(
          "flex size-8 items-center justify-center rounded-full text-[13px] font-bold",
          done ? "bg-ok text-paper" : "border-2 border-rule text-ink-2",
        )}
      >
        {done ? <IconCheck size={16} strokeWidth={2.4} /> : n}
        {done && <span className="sr-only">Step {n}, done</span>}
      </span>
      <div className="min-w-0">
        <h2 className="pt-1 text-[16px] font-bold text-ink">{title}</h2>
        <div className="mt-2 text-[13.5px] text-ink-2">{children}</div>
      </div>
    </li>
  );
}

function KeyRow({ k }: { k: ApiKey }) {
  return (
    <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
      <span className="w-44 text-ink">{k.role === "agent" ? "Agent key" : `Tool key for ${k.bound_name}`}</span>
      <span className="break-all font-mono text-[12.5px] text-ink">
        {k.prefix}
        <span aria-hidden className="text-ink-3">
          ••••••••••••
        </span>
      </span>
      <CopyButton value={k.prefix} label="Copy prefix" srLabel={`of the ${k.role} key`} className="px-1.5 py-0.5" />
    </div>
  );
}

function Check({ ok, children }: { ok: boolean; children: ReactNode }) {
  return (
    <li className="flex items-start gap-2">
      {ok ? (
        <IconCheck size={16} strokeWidth={2.4} className="mt-0.5 shrink-0 text-ok" />
      ) : (
        <IconAlert size={16} className="mt-0.5 shrink-0 text-warn" />
      )}
      <span className="sr-only">{ok ? "OK: " : "Needs attention: "}</span>
      <div className="min-w-0 text-ink">{children}</div>
    </li>
  );
}

/**
 * Names go into code the user copies and runs, so only names that match the
 * ingest name rule (docs/api/ingest-api.md) are used; anything else falls back.
 */
const SAFE_NAME = /^[a-z0-9][a-z0-9._-]{0,62}$/;
const safeName = (...names: (string | null | undefined)[]) => names.find((n) => n && SAFE_NAME.test(n)) ?? undefined;

async function Setup({ params }: Pick<PageProps<"/p/[project]/setup">, "params">) {
  const { project } = await params;
  const s = await api.getSetup(project);
  if (!s) return <ProjectNotFound />;
  const active = s.keys.filter((k) => !k.revoked_at);
  const agentKey = active.find((k) => k.role === "agent");
  const toolKey = active.find((k) => k.role === "tool");
  const agentName = safeName(...s.agents_seen.map((a) => a.name)) ?? "my-agent";
  const toolName = safeName(toolKey?.bound_name, ...s.tools_seen.map((t) => t.name)) ?? "my-tool";

  const waiting = !s.first_event_at || !s.agents_seen.length || !s.tools_seen.length;
  return (
    <>
    {/* While setup waits for agents and tools to report, the checks below update on their own. */}
    <LiveRefresh active={API_MODE === "live" && waiting} doneMessage="Agents and tools are reporting." />
    <ol className="space-y-4">
      <Step n={1} title="Project created" done>
        <p>
          <span className="font-semibold text-ink">{s.project.name}</span> (<span className="font-mono text-[12.5px]">{s.project.slug}</span>),
          created {day(s.project.created_at)}.
        </p>
      </Step>

      <Step n={2} title="Keys" done={Boolean(agentKey && toolKey)}>
        <div className="space-y-2">
          {agentKey && <KeyRow k={agentKey} />}
          {toolKey && <KeyRow k={toolKey} />}
        </div>
        {/* Always mounted: creating the last missing key must not unmount the form that shows its secret. */}
        <div className="mt-3">
          {!(agentKey && toolKey) && (
            <p className="mb-2 text-[13px] text-ink-2">
              {agentKey ? "Create a tool key, bound to the tool it reports for." : toolKey ? "Create an agent key." : "Create an agent key, then a tool key."}
            </p>
          )}
          <NewKeyForm project={project} />
        </div>
        <p className="mt-2 text-[12.5px] text-ink-3">
          A full key is shown once, when it is created; store it as a secret named CHAINSIGHT_API_KEY. ChainSight keeps only its
          prefix and a hash. Manage every key under{" "}
          <Link href={`/p/${encodeURIComponent(project)}/settings#keys`} className="underline">
            Settings
          </Link>
          .
        </p>
      </Step>

      <Step n={3} title="Instrument each agent" done={s.agents_seen.length > 0}>
        <SnippetTabs
          name="agent-snippet"
          snippets={[
            {
              id: "a2a",
              label: "A2A SDK",
              code: `import chainsight as cs\ncs.init(agent="${agentName}"); cs.instrument_a2a()`,
              note: "instrument_a2a() wraps the A2A client and executor, so hops, credentials and claims are recorded without more code.",
            },
            {
              id: "python",
              label: "Plain Python",
              code: `import chainsight as cs\ncs.init(agent="${agentName}")\nhttp = cs.http_client()  # adds traceparent and baggage\n\nwith cs.step("${toolName}", "orders.refund", resource_ref="orders/42"):\n    http.post(f"{ORDERS_URL}/orders/42/refund")`,
              note: "Without A2A, wrap each tool operation in cs.step() and report what the agent tells its caller with cs.claim().",
            },
          ]}
        />
      </Step>

      <Step n={4} title="Instrument the tool" done={s.tools_seen.length > 0}>
        <CodeBlock
          label="Tool snippet"
          code={`import chainsight.tool as cst\ncst.init(tool="${toolName}"); app.add_middleware(cst.ASGIMiddleware)`}
        />
        <p className="mt-2 text-[12.5px] text-ink-2">
          Use the tool key: it is bound to {toolName}. In a handler, cst.decide() and cst.effect() record the decision and the
          record versions; without them the middleware maps HTTP status codes.
        </p>
      </Step>

      <Step n={5} title="Check that events arrive" done={Boolean(s.first_event_at)}>
        <ul className="space-y-2.5">
          <Check ok={Boolean(s.first_event_at)}>
            {s.first_event_at ? (
              <>
                First event received {day(s.first_event_at)}, {time(s.first_event_at)} UTC at{" "}
                <span className="font-mono text-[12.5px]">{s.ingest_url}</span>
              </>
            ) : (
              "Waiting for the first event"
            )}
          </Check>
          <Check ok={s.agents_seen.length > 0}>
            {s.agents_seen.length} {s.agents_seen.length === 1 ? "agent" : "agents"} reporting
            <ul className="mt-1 space-y-0.5 text-[12.5px] text-ink-2">
              {s.agents_seen.map((a) => (
                <li key={a.name}>
                  <span className="font-semibold text-ink">{a.name}</span>, {a.events_24h} events in 24 hours, last at {time(a.last_seen, false)} UTC
                </li>
              ))}
            </ul>
          </Check>
          <Check ok={s.tools_seen.length > 0}>
            {s.tools_seen.length} {s.tools_seen.length === 1 ? "tool" : "tools"} reporting
            <ul className="mt-1 space-y-0.5 text-[12.5px] text-ink-2">
              {s.tools_seen.map((t) => (
                <li key={t.name}>
                  <span className="font-semibold text-ink">{t.name}</span>
                  {t.operations.length > 0 && <>: <span className="font-mono">{t.operations.join(", ")}</span></>}
                </li>
              ))}
            </ul>
          </Check>
          {/* With nothing received, "every call" would be true of no calls: show these once there is evidence. */}
          {s.agents_seen.length > 0 && (
            <Check ok={s.context_missing_calls === 0}>
              {s.context_missing_calls === 0
                ? "Every call carried ChainSight context"
                : `${s.context_missing_calls} calls arrived without ChainSight context: check that each agent calls instrument_a2a() or uses cs.http_client()`}
            </Check>
          )}
          {s.tools_seen.length > 0 && (
            <Check ok={s.unlinked_tool_reports === 0}>
              {s.unlinked_tool_reports === 0
                ? "Every tool report linked to an agent step"
                : `${s.unlinked_tool_reports} tool reports could not be linked to an agent step`}
            </Check>
          )}
        </ul>
      </Step>
    </ol>
    </>
  );
}
