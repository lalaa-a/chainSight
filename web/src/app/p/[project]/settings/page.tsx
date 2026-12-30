import type { Metadata } from "next";
import { ProjectNotFound } from "@/components/not-found";
import { Suspense } from "react";
import { PageHeading, PageSkeleton, Section } from "@/components/page";
import { NewKeyForm } from "@/components/settings/new-key-form";
import { RevokeKeyButton } from "@/components/settings/revoke-key-button";
import { SettingsForm } from "@/components/settings/settings-form";
import { api, API_MODE } from "@/lib/api/client";
import { day, time } from "@/lib/format";

export const metadata: Metadata = { title: "Settings" };

export default function SettingsPage({ params }: PageProps<"/p/[project]/settings">) {
  return (
    <>
      <PageHeading title="Settings" lede="Keys and project behaviour. Only project owners can change them." />
      <Suspense fallback={<PageSkeleton rows={4} />}>
        <Settings params={params} />
      </Suspense>
    </>
  );
}

const th = "px-3 py-2 text-left text-[12px] font-semibold text-ink-3";

async function Settings({ params }: Pick<PageProps<"/p/[project]/settings">, "params">) {
  const { project } = await params;
  const [keys, settings] = await Promise.all([api.listKeys(project), api.getSettings(project)]);
  if (!settings) return <ProjectNotFound />;

  return (
    <>
      <Section
        id="keys"
        className="mt-0"
        title="API keys"
        description="Agent keys send agent events. A tool key is bound to one tool. A key's secret is shown once, when it is created."
      >
        <NewKeyForm project={project} />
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
                      {!revoked && <RevokeKeyButton project={project} keyId={k.key_id} label={k.label} />}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </Section>

      <Section
        id="project-settings"
        title="Project settings"
        description={API_MODE === "live" ? undefined : "The sample-data demo shows these values but does not save changes."}
      >
        <SettingsForm project={project} settings={settings} />
      </Section>
    </>
  );
}
