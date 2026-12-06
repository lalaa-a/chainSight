import type { Metadata } from "next";
import { notFound } from "next/navigation";
import { Suspense, type ReactNode } from "react";
import { PageHeading, PageSkeleton, Section } from "@/components/page";
import { ScopeList } from "@/components/marks";
import { api } from "@/lib/api/client";
import { day, time } from "@/lib/format";

export const metadata: Metadata = { title: "Settings" };

export default function SettingsPage({ params }: PageProps<"/p/[project]/settings">) {
  return (
    <>
      <PageHeading title="Settings" lede="Keys and project behaviour. Read-only in the prototype; editing arrives with the API." />
      <Suspense fallback={<PageSkeleton rows={4} />}>
        <Settings params={params} />
      </Suspense>
    </>
  );
}

const th = "px-3 py-2 text-left text-[12px] font-semibold text-ink-3";

function Setting({ label, hint, children }: { label: string; hint?: string; children: ReactNode }) {
  return (
    <div className="grid gap-1 border-b border-rule-2 py-3 last:border-b-0 sm:grid-cols-[220px_1fr] sm:gap-4">
      <dt>
        <span className="text-[13.5px] font-semibold text-ink">{label}</span>
        {hint && <span className="block text-[12.5px] text-ink-3">{hint}</span>}
      </dt>
      <dd className="text-[13.5px] text-ink">{children}</dd>
    </div>
  );
}

async function Settings({ params }: Pick<PageProps<"/p/[project]/settings">, "params">) {
  const { project } = await params;
  const [keys, settings] = await Promise.all([api.listKeys(project), api.getSettings(project)]);
  if (!settings) notFound();

  return (
    <>
      <Section
        id="keys"
        className="mt-0"
        title="API keys"
        description="Agent keys send agent events. A tool key is bound to one tool. A key's secret is shown once, when it is created."
      >
        <div className="relative overflow-x-auto rounded-xl border border-rule bg-paper">
          <table className="w-full min-w-[760px] border-collapse">
            <thead className="border-b border-rule">
              <tr>
                <th scope="col" className={th}>Label</th>
                <th scope="col" className={th}>Role</th>
                <th scope="col" className={th}>Bound to</th>
                <th scope="col" className={th}>Prefix</th>
                <th scope="col" className={th}>Created</th>
                <th scope="col" className={th}>Last used</th>
                <th scope="col" className={th}>Status</th>
                <th scope="col" className={th}>
                  <span className="sr-only">Actions</span>
                </th>
              </tr>
            </thead>
            <tbody>
              {keys.map((k) => {
                const revoked = Boolean(k.revoked_at);
                return (
                  <tr key={k.key_id} className={`border-b border-rule-2 text-[13px] last:border-b-0 ${revoked ? "text-ink-3" : "text-ink"}`}>
                    <td className="px-3 py-2.5 font-semibold">{k.label}</td>
                    <td className="px-3 py-2.5">{k.role}</td>
                    <td className="px-3 py-2.5">{k.bound_name ?? <span className="text-ink-3">any agent</span>}</td>
                    <td className="px-3 py-2.5 font-mono text-[12.5px]">{k.prefix}</td>
                    <td className="px-3 py-2.5">{day(k.created_at)}</td>
                    <td className="px-3 py-2.5">
                      {k.last_used_at ? `${day(k.last_used_at)}, ${time(k.last_used_at, false)} UTC` : "Never"}
                    </td>
                    <td className="px-3 py-2.5">
                      {revoked ? (
                        <span className="line-through decoration-ink-3">Revoked {day(k.revoked_at!)}</span>
                      ) : (
                        <span className="font-semibold text-ok">Active</span>
                      )}
                    </td>
                    <td className="px-3 py-2.5 text-right">
                      {!revoked && (
                        <button
                          type="button"
                          disabled
                          title="Read-only in the prototype"
                          className="rounded-md border border-rule px-2 py-0.5 text-[12.5px] font-semibold text-ink-3"
                        >
                          Revoke
                        </button>
                      )}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </Section>

      <Section id="project-settings" title="Project settings" description="Read-only in the prototype.">
        <dl className="rounded-xl border border-rule bg-paper px-4">
          <Setting label="Retention" hint="Raw events and run detail are deleted after this">
            {settings.retention_days} days
          </Setting>
          <Setting label="Settle window" hint="Quiet time after the root claim before verdicts are final">
            {settings.settle_after_s} seconds
          </Setting>
          <Setting label="Sensitive scope patterns" hint="An unused match makes excess privilege medium severity">
            <ScopeList scopes={settings.sensitive_scope_patterns} />
          </Setting>
          <Setting label="Identity scopes" hint="Ignored by the excess-privilege rule">
            <ScopeList scopes={settings.identity_scopes} />
          </Setting>
          <Setting label="Ruleset version" hint="Set by the server">
            <span className="font-mono text-[12.5px]">{settings.ruleset_version}</span>
          </Setting>
        </dl>
      </Section>
    </>
  );
}
