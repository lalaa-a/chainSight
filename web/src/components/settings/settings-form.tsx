"use client";

import { useActionState, type ReactNode } from "react";
import { saveSettings, type SettingsState, type SettingsValues } from "@/lib/api/project-actions";
import type { ProjectSettings } from "@/lib/api/types";
import { field, primary } from "./form-styles";

function Row({ id, label, hint, children }: { id: string; label: string; hint: string; children: ReactNode }) {
  return (
    <div className="grid gap-1 border-b border-rule-2 py-3 last:border-b-0 sm:grid-cols-[220px_1fr] sm:gap-4">
      <div>
        <label htmlFor={id} className="text-[13.5px] font-semibold text-ink">
          {label}
        </label>
        <span id={`${id}-hint`} className="block text-[12.5px] text-ink-3">
          {hint}
        </span>
      </div>
      <div>{children}</div>
    </div>
  );
}

export function SettingsForm({ project, settings }: { project: string; settings: ProjectSettings }) {
  const [state, action, pending] = useActionState<SettingsState, FormData>(saveSettings, {
    error: null,
    saved: false,
    values: null,
  });
  // After a failed save, keep what was typed (React resets the form when the action ends).
  const v: SettingsValues = state.values ?? {
    retention_days: String(settings.retention_days),
    settle_after_s: String(settings.settle_after_s),
    sensitive_scope_patterns: settings.sensitive_scope_patterns.join("\n"),
    identity_scopes: settings.identity_scopes.join("\n"),
  };
  const area = `${field} min-h-[88px] font-mono text-[12.5px]`;

  return (
    <form action={action} key={JSON.stringify(v)} className="rounded-xl border border-rule bg-paper px-4">
      <input type="hidden" name="project" value={project} />
      <Row id="retention_days" label="Retention" hint="Raw events and run detail are deleted after this many days (1 to 365)">
        <input id="retention_days" name="retention_days" type="number" min={1} max={365} required
          defaultValue={v.retention_days} aria-describedby="retention_days-hint" className={`${field} max-w-32`} />
      </Row>
      <Row id="settle_after_s" label="Settle window" hint="Quiet seconds after the root claim before verdicts are final (2 to 300)">
        <input id="settle_after_s" name="settle_after_s" type="number" min={2} max={300} required
          defaultValue={v.settle_after_s} aria-describedby="settle_after_s-hint" className={`${field} max-w-32`} />
      </Row>
      <Row id="sensitive_scope_patterns" label="Sensitive scope patterns"
        hint="One per line; * matches any run of characters. An unused match makes excess privilege medium severity">
        <textarea id="sensitive_scope_patterns" name="sensitive_scope_patterns" defaultValue={v.sensitive_scope_patterns}
          aria-describedby="sensitive_scope_patterns-hint" spellCheck={false} className={area} />
      </Row>
      <Row id="identity_scopes" label="Identity scopes" hint="One per line. Ignored by the excess-privilege rule">
        <textarea id="identity_scopes" name="identity_scopes" defaultValue={v.identity_scopes}
          aria-describedby="identity_scopes-hint" spellCheck={false} className={area} />
      </Row>
      <div className="grid gap-1 border-b border-rule-2 py-3 sm:grid-cols-[220px_1fr] sm:gap-4">
        <span className="text-[13.5px] font-semibold text-ink">
          Ruleset version<span className="block text-[12.5px] font-normal text-ink-3">Set by the server</span>
        </span>
        <span className="font-mono text-[12.5px] text-ink">{settings.ruleset_version}</span>
      </div>
      <div className="flex flex-wrap items-center gap-3 py-3">
        <button type="submit" disabled={pending} className={primary}>
          {pending ? "Saving…" : "Save settings"}
        </button>
        {state.error && <p role="alert" className="text-[13px] text-bad">{state.error}</p>}
        {state.saved && (
          <p role="status" className="text-[13px] text-ink-2">
            Saved. Settled runs are re-evaluated in the background when the scope lists change.
          </p>
        )}
      </div>
    </form>
  );
}
