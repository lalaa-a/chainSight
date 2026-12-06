"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { IconChevronRight } from "../icons";

const SECTION: Record<string, string> = {
  runs: "Runs",
  agents: "Permissions",
  setup: "Setup",
  settings: "Settings",
};

export function Breadcrumb({ projectName, base }: { projectName: string; base: string }) {
  const pathname = usePathname();
  const [section, id] = pathname.slice(base.length).split("/").filter(Boolean);
  const crumbs: { label: string; href?: string; mono?: boolean }[] = [{ label: projectName, href: `${base}/runs` }];
  if (section && SECTION[section]) crumbs.push({ label: SECTION[section], href: id ? `${base}/${section}` : undefined });
  if (id) crumbs.push({ label: id.slice(0, 8), mono: true });

  return (
    <nav aria-label="Breadcrumb" className="min-w-0">
      <ol className="flex items-center gap-1 text-[13px] text-ink-2">
        {crumbs.map((c, i) => (
          <li key={i} className="flex min-w-0 items-center gap-1">
            {i > 0 && <IconChevronRight size={13} className="shrink-0 text-ink-3" />}
            {c.href ? (
              <Link href={c.href} className="truncate rounded px-0.5 hover:text-ink hover:underline">
                {c.label}
              </Link>
            ) : (
              <span aria-current="page" className={c.mono ? "font-mono text-[12.5px] text-ink" : "text-ink"}>
                {c.label}
              </span>
            )}
          </li>
        ))}
      </ol>
    </nav>
  );
}
