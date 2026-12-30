import Link from "next/link";
import type { ReactNode } from "react";
import { api } from "@/lib/api/client";
import { IconMatrix, IconPlug, IconRuns, IconSliders, Logo } from "../icons";
import { NavLink } from "./nav-link";
import { ThemeSwitch } from "./theme-switch";

export async function Sidebar({ params }: { params: Promise<{ project: string }> }) {
  const { project } = await params;
  const p = await api.getProject(project);
  if (!p) return <SidebarFrame />; // the page says the project is not found
  const base = `/p/${p.slug}`;
  const attention = p.status_counts.failed + p.status_counts.unverified + p.status_counts.flagged;

  return (
    <SidebarFrame>
      <div className="min-w-0 lg:mt-5">
        <Link href="/" className="block truncate rounded-md px-2.5 py-1 text-[13px] font-semibold text-ink hover:bg-paper/70">
          {p.name}
        </Link>
        <p className="hidden px-2.5 font-mono text-[11.5px] text-ink-3 lg:block">{p.slug}</p>
      </div>
      <nav aria-label="Project" className="w-full min-w-0 max-lg:order-last lg:mt-5">
        <ul className="relative flex gap-1 overflow-x-auto lg:flex-col lg:overflow-visible">
          <li>
            <NavLink href={`${base}/runs`}>
              <IconRuns />
              Runs
              {attention > 0 && (
                <span className="ml-auto rounded-full bg-bad-bg px-1.5 text-[11.5px] font-semibold text-bad">
                  {attention}
                  <span className="sr-only"> need attention</span>
                </span>
              )}
            </NavLink>
          </li>
          <li>
            <NavLink href={`${base}/agents`}>
              <IconMatrix />
              Permissions
            </NavLink>
          </li>
          <li>
            <NavLink href={`${base}/setup`}>
              <IconPlug />
              Setup
            </NavLink>
          </li>
          <li>
            <NavLink href={`${base}/settings`}>
              <IconSliders />
              Settings
            </NavLink>
          </li>
        </ul>
      </nav>
    </SidebarFrame>
  );
}

export function SidebarFrame({ children }: { children?: ReactNode }) {
  return (
    <aside className="flex flex-wrap items-center gap-x-4 gap-y-2 border-b border-rule bg-desk px-4 py-3 lg:sticky lg:top-0 lg:h-dvh lg:flex-col lg:flex-nowrap lg:items-stretch lg:gap-0 lg:border-b-0 lg:border-r lg:px-3 lg:py-4">
      <Link href="/" className="flex items-center gap-2 rounded-md px-2.5 py-1 text-[15px] font-bold tracking-tight text-ink">
        <Logo className="text-lane" />
        ChainSight
      </Link>
      {children}
      <ThemeSwitch className="ml-auto lg:ml-2.5 lg:mt-auto lg:self-start" />
    </aside>
  );
}
