import Link from "next/link";
import { Suspense } from "react";
import { Logo } from "@/components/icons";
import { RunStatusBadge } from "@/components/marks";
import { NewProjectForm } from "@/components/new-project-form";
import { EmptyState, PageHeading, Section, Skeleton } from "@/components/page";
import { ModeBadge } from "@/components/shell/mode-badge";
import { SignOutButton } from "@/components/shell/sign-out-button";
import { ThemeSwitch } from "@/components/shell/theme-switch";
import { api } from "@/lib/api/client";
import { RUN_STATUSES } from "@/lib/labels";

export default function ProjectsPage() {
  return (
    <div className="min-h-dvh">
      <a href="#main" className="skip-link">
        Skip to content
      </a>
      <header className="flex flex-wrap items-center gap-x-3 gap-y-2 border-b border-rule px-4 py-3 sm:px-6">
        <span className="flex items-center gap-2 text-[15px] font-bold tracking-tight text-ink">
          <Logo className="text-lane" />
          ChainSight
        </span>
        <span className="ml-auto flex items-center gap-3">
          <ModeBadge />
          <SignOutButton />
          <ThemeSwitch />
        </span>
      </header>
      <main id="main" tabIndex={-1} className="mx-auto max-w-5xl px-6 py-10 outline-none">
        <PageHeading
          title="Projects"
          lede="Who allowed it, through which agent, and did it really happen? Each project collects the runs of one multi-agent system."
        />
        <Suspense fallback={<Skeleton className="h-36 w-full max-w-md" />}>
          <Projects />
        </Suspense>
        <Section id="new-project" title="New project" description="You become its owner. Next you create its keys and instrument your agents.">
          <NewProjectForm />
        </Section>
      </main>
    </div>
  );
}

async function Projects() {
  const projects = await api.listProjects();
  if (!projects.length) {
    return <EmptyState title="No projects yet" description="Create one below to start collecting runs." />;
  }
  return (
    <ul className="grid gap-4 md:grid-cols-2">
      {projects.map((p) => (
        <li key={p.slug}>
          <Link
            href={`/p/${p.slug}/runs`}
            className="block rounded-xl border border-rule bg-paper p-5 hover:border-ink-3 focus-visible:border-link"
          >
            <span className="block text-[17px] font-bold text-ink">{p.name}</span>
            <span className="mt-0.5 block font-mono text-[12.5px] text-ink-3">{p.slug}</span>
            <span className="mt-3 block text-[13.5px] text-ink-2">{p.runs_7d} runs in the last 7 days</span>
            <span className="mt-3 flex flex-wrap gap-1.5">
              {RUN_STATUSES.map((s) => (
                <span key={s} className="inline-flex items-center gap-1">
                  <RunStatusBadge status={s} />
                  <span className="text-[13px] font-semibold text-ink">{p.status_counts[s]}</span>
                </span>
              ))}
            </span>
          </Link>
        </li>
      ))}
    </ul>
  );
}
