import { api } from "@/lib/api/client";
import type { ReactNode } from "react";
import { Breadcrumb } from "./breadcrumb";
import { ModeBadge } from "./mode-badge";
import { SignOutButton } from "./sign-out-button";
import { ThemeSwitch } from "./theme-switch";
import { TraceSearch } from "./trace-search";

export async function TopBar({ params }: { params: Promise<{ project: string }> }) {
  const { project } = await params;
  const p = await api.getProject(project);
  const base = `/p/${project}`;
  return (
    <TopBarFrame>
      <Breadcrumb projectName={p?.name ?? project} base={base} />
      <div className="ml-auto flex w-full min-w-0 items-center gap-3 sm:w-auto">
        <TraceSearch base={base} />
        <ModeBadge />
        <SignOutButton />
        <ThemeSwitch />
      </div>
    </TopBarFrame>
  );
}

export function TopBarFrame({ children }: { children?: ReactNode }) {
  return (
    <header className="flex min-h-14 flex-wrap items-center gap-3 border-b border-rule px-4 py-2.5 lg:px-8">{children}</header>
  );
}
