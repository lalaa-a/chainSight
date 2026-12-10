"use client";

import { useActionState, useState } from "react";
import { CopyButton } from "@/components/copy-button";
import { createKey, type NewKeyState } from "@/lib/api/project-actions";
import { field, primary } from "./form-styles";

/** Creates an agent or tool key and shows its secret this once. */
export function NewKeyForm({ project }: { project: string }) {
  const [state, action, pending] = useActionState<NewKeyState, FormData>(createKey, { error: null, created: null });
  const [role, setRole] = useState<"agent" | "tool">("agent");
  const created = state.created;

  return (
    <div className="mb-4 rounded-xl border border-rule bg-paper p-4">
      <form action={action} className="grid gap-3 sm:grid-cols-[140px_1fr_1fr_auto] sm:items-end">
        <input type="hidden" name="project" value={project} />
        <label className="text-[13px] font-semibold text-ink">
          Role
          <select
            name="role"
            value={role}
            onChange={(e) => setRole(e.target.value as "agent" | "tool")}
            className={field}
          >
            <option value="agent">Agent</option>
            <option value="tool">Tool</option>
          </select>
        </label>
        <label className="text-[13px] font-semibold text-ink">
          Label
          <input name="label" required maxLength={80} placeholder="support-agents, production" className={field} />
        </label>
        <label className={`text-[13px] font-semibold ${role === "tool" ? "text-ink" : "text-ink-3"}`}>
          Tool name
          <input
            name="bound_name"
            disabled={role !== "tool"}
            required={role === "tool"}
            pattern="[a-z0-9][a-z0-9._\-]{0,62}"
            placeholder={role === "tool" ? "orders-db" : "Agent keys are not bound"}
            className={`${field} disabled:bg-paper-2`}
          />
        </label>
        <button type="submit" disabled={pending} className={primary}>
          {pending ? "Creating…" : "Create key"}
        </button>
      </form>
      {state.error && (
        <p role="alert" className="mt-3 text-[13px] text-bad">
          {state.error}
        </p>
      )}
      {created && (
        <div role="status" className="mt-4 rounded-md border border-ok/40 p-3 text-[13px] text-ink">
          <p className="font-semibold">
            Created {created.role === "tool" ? `a tool key for ${created.bound_name}` : "an agent key"}: {created.label}
          </p>
          <p className="mt-1 text-ink-2">
            Copy the key now and store it as a secret. It is not shown again, and ChainSight keeps only its hash.
          </p>
          <div className="mt-2 flex flex-wrap items-center gap-2">
            <code className="break-all rounded bg-paper-2 px-2 py-1 font-mono text-[12.5px]">{created.secret}</code>
            <CopyButton value={created.secret} label="Copy key" srLabel="the new key" className="px-1.5 py-0.5" />
          </div>
        </div>
      )}
    </div>
  );
}
