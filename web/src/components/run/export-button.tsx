"use client";

import { useState } from "react";
import type { EvidenceBundle, HopDetail, RunDetail, StepDetail } from "@/lib/api/types";
import { canonicalJson, downloadJson, sha256Hex } from "@/lib/download";
import { IconDownload } from "../icons";

/**
 * Prototype export: assembles the EvidenceBundle in the browser from the data
 * already on the page and hashes it the way the server will (sha256 over the
 * canonical JSON of every other field). Live mode downloads
 * GET .../runs/{trace_id}/export instead (docs/ui/ui-backend-integration.md section 8).
 */
export function ExportButton({
  project,
  run,
  hops,
  steps,
  live = false,
}: {
  project: string;
  run: RunDetail;
  hops: HopDetail[];
  steps: StepDetail[];
  /** Download the server's sealed bundle instead of building one here. */
  live?: boolean;
}) {
  const [hash, setHash] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function exportBundle() {
    setBusy(true);
    setError(null);
    try {
      const body: Omit<EvidenceBundle, "sha256"> = {
        bundle_version: 1,
        generated_at: new Date().toISOString(),
        project,
        run,
        hops,
        steps,
      };
      const sha256 = await sha256Hex(canonicalJson(body));
      downloadJson(`chainsight-${run.run.trace_id}.json`, { ...body, sha256 } satisfies EvidenceBundle);
      setHash(sha256);
    } catch {
      setError("The export could not be built. Try again, or refresh the page first.");
    } finally {
      setBusy(false);
    }
  }

  if (live) {
    return (
      <a
        href={`/p/${encodeURIComponent(project)}/runs/${encodeURIComponent(run.run.trace_id)}/export`}
        className="inline-flex items-center gap-1.5 rounded-md bg-ink px-2.5 py-1 text-[12.5px] font-semibold text-paper hover:opacity-90"
      >
        <IconDownload size={14} />
        Export evidence (JSON)
      </a>
    );
  }

  return (
    <span className="inline-flex flex-wrap items-center gap-2">
      <button
        type="button"
        onClick={exportBundle}
        disabled={busy}
        className="inline-flex items-center gap-1.5 rounded-md bg-ink px-2.5 py-1 text-[12.5px] font-semibold text-paper hover:opacity-90 disabled:opacity-60"
      >
        <IconDownload size={14} />
        {busy ? "Exporting…" : "Export evidence (JSON)"}
      </button>
      <span aria-live="polite" className="font-mono text-[12px] text-ink-3">
        {hash && <>SHA-256 {hash.slice(0, 12)}…</>}
      </span>
      {error && (
        <span role="alert" className="text-[12px] text-bad">
          {error}
        </span>
      )}
    </span>
  );
}
