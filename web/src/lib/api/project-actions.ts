"use server";
/**
 * Owner changes on the Settings page: create and revoke keys, edit project settings
 * (query-api §13; ADR-0010). The API authorises every call; these only shape the request and the reply.
 */
import { refresh } from "next/cache";
import type { ApiKey, CreatedApiKey, ProjectSettings } from "./types";
import { send } from "./upstream";

const DEMO = "The sample-data demo does not save changes. Connect the API to make this change.";
const isLive = () => process.env.CHAINSIGHT_API_MODE === "live";
const projectPath = (form: FormData) => `/projects/${encodeURIComponent(String(form.get("project") ?? ""))}`;
const text = (form: FormData, name: string) => String(form.get(name) ?? "").trim();

export type NewKeyState = { error: string | null; created: CreatedApiKey | null };

export async function createKey(_: NewKeyState, form: FormData): Promise<NewKeyState> {
  const role = text(form, "role");
  const label = text(form, "label");
  const bound = text(form, "bound_name");
  if (role !== "agent" && role !== "tool") return { error: "Choose agent or tool.", created: null };
  if (!label) return { error: "Give the key a label, such as where it runs.", created: null };
  if (role === "tool" && !bound) return { error: "Name the tool this key reports for.", created: null };
  if (!isLive()) return { error: DEMO, created: null };

  const sent = await send<CreatedApiKey>("POST", `${projectPath(form)}/keys`, {
    role,
    label,
    ...(role === "tool" ? { bound_name: bound } : {}),
  });
  if (!sent.ok) return { error: sent.message, created: null };
  refresh();
  return { error: null, created: sent.data };
}

export type RevokeState = { error: string | null };

export async function revokeKey(_: RevokeState, form: FormData): Promise<RevokeState> {
  if (!isLive()) return { error: DEMO };
  const keyId = encodeURIComponent(text(form, "key_id"));
  const sent = await send<ApiKey>("POST", `${projectPath(form)}/keys/${keyId}/revoke`);
  if (!sent.ok) return { error: sent.message };
  refresh();
  return { error: null };
}

export type SettingsValues = {
  retention_days: string;
  settle_after_s: string;
  sensitive_scope_patterns: string;
  identity_scopes: string;
};
export type SettingsState = { error: string | null; saved: boolean; values: SettingsValues | null };

/** Entries separated by lines or spaces (a scope cannot contain whitespace); blanks dropped. */
function list(value: string): string[] {
  return value.split(/\s+/).filter(Boolean);
}

// The API's own limits (SettingsPatch), checked here to name the line at fault in plain words.
const PATTERN = /^[A-Za-z0-9._:*-]{1,64}$/;
const SCOPE = /^[\x21-\x7e]{1,128}$/;

function badEntry(name: string, entries: string[], ok: RegExp, rule: string): string | null {
  if (entries.length > 50) return `${name} can hold at most 50 entries.`;
  const bad = entries.find((e) => !ok.test(e));
  return bad === undefined ? null : `${name}: "${bad}" is not allowed. ${rule}`;
}

export async function saveSettings(_: SettingsState, form: FormData): Promise<SettingsState> {
  const values: SettingsValues = {
    retention_days: text(form, "retention_days"),
    settle_after_s: text(form, "settle_after_s"),
    sensitive_scope_patterns: String(form.get("sensitive_scope_patterns") ?? ""),
    identity_scopes: String(form.get("identity_scopes") ?? ""),
  };
  const fail = (error: string): SettingsState => ({ error, saved: false, values });
  const retention = Number(values.retention_days);
  const settle = Number(values.settle_after_s);
  if (!Number.isInteger(retention) || retention < 1 || retention > 365) return fail("Retention is 1 to 365 days.");
  if (!Number.isInteger(settle) || settle < 2 || settle > 300) return fail("The settle window is 2 to 300 seconds.");
  const patterns = list(values.sensitive_scope_patterns);
  const identity = list(values.identity_scopes);
  const bad =
    badEntry("Sensitive scope patterns", patterns, PATTERN,
      "Use up to 64 letters, digits and . _ : * - per pattern.") ??
    badEntry("Identity scopes", identity, SCOPE, "Use up to 128 printable ASCII characters per scope.");
  if (bad) return fail(bad);
  if (!isLive()) return fail(DEMO);

  const sent = await send<ProjectSettings>("PATCH", `${projectPath(form)}/settings`, {
    retention_days: retention,
    settle_after_s: settle,
    sensitive_scope_patterns: patterns,
    identity_scopes: identity,
  });
  if (!sent.ok) return fail(sent.message);
  refresh();
  return { error: null, saved: true, values: null };
}
