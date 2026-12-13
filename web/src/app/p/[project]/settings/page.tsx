import type { Metadata } from "next";
import { notFound } from "next/navigation";
import { Suspense } from "react";
import { PageHeader, PageSkeleton, Section } from "@/components/page";
import { KeysTable } from "@/components/settings/keys-table";
import { NewKeyForm } from "@/components/settings/new-key-form";
import { SettingsForm } from "@/components/settings/settings-form";
import { api, API_MODE } from "@/lib/api/client";

export const metadata: Metadata = { title: "Settings" };

export default function SettingsPage({ params }: PageProps<"/p/[project]/settings">) {
  return (
    <>
      <PageHeader title="Settings" subtitle="Keys and project behaviour. Only project owners can change them." />
      <Suspense fallback={<PageSkeleton rows={4} />}>
        <Settings params={params} />
      </Suspense>
    </>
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
        <NewKeyForm project={project} />
        <KeysTable project={project} keys={keys} />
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
