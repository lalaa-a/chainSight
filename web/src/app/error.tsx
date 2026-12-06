"use client";

import { ErrorPanel } from "@/components/error-panel";

/** Catches errors on the projects page and in the project layout (sidebar, top bar). */
export default function RootError({ error, retry }: { error: unknown; retry: () => void }) {
  return (
    <main id="main" className="mx-auto max-w-2xl px-6 py-24">
      <ErrorPanel error={error} retry={retry} />
    </main>
  );
}
