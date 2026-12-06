"use client";

import { ErrorPanel } from "@/components/error-panel";

/** Catches errors in a project's pages; the sidebar and top bar stay usable. */
export default function ProjectError({ error, retry }: { error: unknown; retry: () => void }) {
  return <ErrorPanel error={error} retry={retry} />;
}
