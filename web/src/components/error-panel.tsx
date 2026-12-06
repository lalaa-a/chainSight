"use client";

import { useEffect } from "react";

/**
 * Body of the error.tsx boundaries. Errors from Server Components arrive with a
 * redacted message and a digest that matches the server log, so the panel shows
 * the digest rather than the message.
 */
export function ErrorPanel({ error, retry }: { error: unknown; retry: () => void }) {
  useEffect(() => {
    console.error(error);
  }, [error]);
  const digest = typeof error === "object" && error !== null && "digest" in error ? String(error.digest) : null;

  return (
    <div role="alert" className="rounded-xl border border-bad/40 bg-bad-bg px-6 py-8">
      <h1 className="text-[18px] font-bold text-ink">This page could not be loaded</h1>
      <p className="mt-1 max-w-[60ch] text-[13.5px] text-ink-2">
        The ChainSight API did not return the data for this page. Try again. If it keeps failing, check that the API is
        running and that you are still signed in.
      </p>
      {digest && (
        <p className="mt-2 text-[12.5px] text-ink-2">
          Reference for the server log: <span className="font-mono">{digest}</span>
        </p>
      )}
      <button
        type="button"
        onClick={() => retry()}
        className="mt-4 rounded-md bg-ink px-3 py-1.5 text-[13px] font-semibold text-paper"
      >
        Try again
      </button>
    </div>
  );
}
