"use client";

import { useActionState, useState } from "react";
import { revokeKey, type RevokeState } from "@/lib/api/project-actions";

/** Two steps, because a revoked key stops working at once and cannot be restored. */
export function RevokeKeyButton({ project, keyId, label }: { project: string; keyId: string; label: string }) {
  const [state, action, pending] = useActionState<RevokeState, FormData>(revokeKey, { error: null });
  const [confirming, setConfirming] = useState(false);
  const small = "rounded-md border px-2 py-0.5 text-[12.5px] font-semibold disabled:opacity-60";

  if (!confirming) {
    return (
      <button type="button" onClick={() => setConfirming(true)} className={`${small} border-rule text-ink`}>
        Revoke
      </button>
    );
  }
  return (
    <form action={action} className="inline-flex flex-wrap items-center justify-end gap-1.5">
      <input type="hidden" name="project" value={project} />
      <input type="hidden" name="key_id" value={keyId} />
      <button type="submit" disabled={pending} aria-label={`Revoke ${label} now`} className={`${small} border-bad text-bad`}>
        {pending ? "Revoking…" : "Revoke now"}
      </button>
      <button type="button" onClick={() => setConfirming(false)} className={`${small} border-rule text-ink-2`}>
        Keep
      </button>
      {state.error && (
        <span role="alert" className="block w-full text-right text-[12px] font-normal text-bad">
          {state.error}
        </span>
      )}
    </form>
  );
}
