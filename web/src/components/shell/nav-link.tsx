"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import type { ReactNode } from "react";
import { cx } from "@/lib/cx";

export function NavLink({ href, children }: { href: string; children: ReactNode }) {
  const pathname = usePathname();
  const active = pathname === href || pathname.startsWith(`${href}/`);
  return (
    <Link
      href={href}
      aria-current={active ? "page" : undefined}
      className={cx(
        "flex items-center gap-2.5 rounded-md px-2.5 py-1.5 text-[13.5px] font-medium",
        active ? "bg-paper text-ink shadow-[inset_3px_0_0_var(--link)]" : "text-ink-2 hover:bg-paper/70 hover:text-ink",
      )}
    >
      {children}
    </Link>
  );
}
