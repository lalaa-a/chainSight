"use client";

import { useSelectedLayoutSegments } from "next/navigation";
import type { ReactNode } from "react";

export function ProjectShell({ children }: { children: ReactNode }) {
  const segments = useSelectedLayoutSegments();
  const runsIndex = segments.length === 1 && segments[0] === "runs";

  return (
    <div
      className="project-shell min-h-dvh lg:grid lg:grid-cols-[236px_minmax(0,1fr)]"
      data-runs-index={runsIndex ? "" : undefined}
    >
      {children}
    </div>
  );
}
