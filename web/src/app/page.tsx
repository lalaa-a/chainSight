import { Suspense } from "react";
import { Logo } from "@/components/icons";
import { ProjectDirectory } from "@/components/project-directory";
import { NewProjectForm } from "@/components/new-project-form";
import { EmptyState, PageHeading, Section, Skeleton } from "@/components/page";
import { ModeBadge } from "@/components/shell/mode-badge";
import { SignOutButton } from "@/components/shell/sign-out-button";
import { ThemeSwitch } from "@/components/shell/theme-switch";
import { api, API_MODE } from "@/lib/api/client";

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
          lede="Monitor agent runs and investigate permission or verification issues."
        />
        <Suspense fallback={<Skeleton className="h-36 w-full max-w-md" />}>
          <Projects />
        </Suspense>
        <Section id="new-project" title="New project" description={API_MODE === "mock" ? "Preview the form below. The sample-data demo does not save new projects." : "You become its owner. Next you create its keys and instrument your agents."}>
          {API_MODE === "mock" ? <NewProjectForm /> : (
            <details><summary className="cursor-pointer font-semibold">Create a project</summary><NewProjectForm /></details>
          )}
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
  return <ProjectDirectory projects={projects} />;
}
