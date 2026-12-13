"use client";

import type { MouseEvent, ReactNode } from "react";
import { openDrawer, type DrawerKind } from "./drawer-state";

/**
 * A real link to `?hop=` / `?step=` that opens the drawer in place.
 * Works inside HTML and inside SVG (React gives it the SVG namespace there).
 */
export function DrawerLink({
  kind,
  id,
  label,
  className,
  children,
  pressed,
}: {
  kind: DrawerKind;
  id: string;
  label?: string;
  className?: string;
  children: ReactNode;
  pressed?: boolean;
}) {
  function onClick(e: MouseEvent<Element>) {
    if (e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
    e.preventDefault();
    openDrawer(kind, id);
  }
  return (
    <a
      role={pressed === undefined ? undefined : "button"}
      aria-pressed={pressed}
      tabIndex={pressed === undefined ? undefined : 0}
      onKeyDown={(event) => {
        if (pressed !== undefined && event.key === " ") {
          event.preventDefault();
          if (!event.repeat) openDrawer(kind, id);
        }
      }}
      href={`?${kind}=${encodeURIComponent(id)}`} aria-label={label} className={className} onClick={onClick}>
      {children}
    </a>
  );
}
