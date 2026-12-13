"use server";
/**
 * Owner changes on the Settings page: create and revoke keys, edit project settings
 * (query-api §13; ADR-0010). The API authorises every call; these only shape the request and the reply.
 */
import { refresh } from "next/cache";
import { redirect } from "next/navigation";
import type { ApiKey, CreatedApiKey, ProjectSettings, ProjectSummary } from "./types";
import { isProjectSlug, isUuid, send } from "./upstream";

const DEMO = "The sample-data demo does not save changes. Connect the API to make this change.";
const isLive = () => process.env.CHAINSIGHT_API_MODE === "live";
const text = (form: FormData, name: string) => String(form.get(name) ?? "").trim();
/** null when the form's project is not a project slug, so it cannot reshape the upstream path. */
function projectPath(form: FormData): string | null {
  const project = text(form, "project");
  return isProjectSlug(project) ? `/projects/${project}` : null;
}
const NO_PROJECT = "This page's project is not valid. Reload the page.";

export type NewKeyValues = { role: string; label: string; bound_name: string };
/** `created` is this submit's new key only; the form keeps earlier ones itself. */
export type NewKeyState = { error: string | null; created: CreatedApiKey | null; values: NewKeyValues | null };

/** Takes the form only: the caller does not pass its previous state, which may hold a secret, back up here. */
export async function createKey(form: FormData): Promise<NewKeyState> {
  const values = { role: text(form, "role"), label: text(form, "label"), bound_name: text(form, "bound_name") };
  const fail = (error: string): NewKeyState => ({ error, created: null, values });
  const { role, label, bound_name: bound } = values;
  if (role !== "agent" && role !== "tool") return fail("Choose agent or tool.");
  if (!label) return fail("Give the key a label, such as where it runs.");
  if (role === "tool" && !bound) return fail("Name the tool this key reports for.");
  if (!isLive()) return fail(DEMO);
  const path = projectPath(form);
  if (!path) return fail(NO_PROJECT);

  const sent = await send<CreatedApiKey>("POST", `${path}/keys`, {
    role,
    label,
    ...(role === "tool" ? { bound_name: bound } : {}),
  });
  if (!sent.ok) return fail(sent.message);
  refresh();
  return { error: null, created: sent.data, values: null };
}

export type RevokeState = { error: string | null; revoked: boolean };

export async function revokeKey(_: RevokeState, form: FormData): Promise<RevokeState> {
  if (!isLive()) return { error: DEMO, revoked: false };
  const path = projectPath(form);
  const keyId = text(form, "key_id");
  if (!path || !isUuid(keyId)) return { error: NO_PROJECT, revoked: false };
  const sent = await send<ApiKey>("POST", `${path}/keys/${keyId}/revoke`);
  if (!sent.ok) return { error: sent.message, revoked: false };
  refresh();
  return { error: null, revoked: true };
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
  const path = projectPath(form);
  if (!path) return fail(NO_PROJECT);

  const sent = await send<ProjectSettings>("PATCH", `${path}/settings`, {
    retention_days: retention,
    settle_after_s: settle,
    sensitive_scope_patterns: patterns,
    identity_scopes: identity,
  });
  if (!sent.ok) return fail(sent.message);
  refresh();
  return { error: null, saved: true, values: null };
}

export type NewProjectState = { error: string | null; values: { name: string; slug: string } | null };

/** Any signed-in user may create a project and becomes its owner; setup is the next step. */
export async function createProject(_: NewProjectState, form: FormData): Promise<NewProjectState> {
  const values = { name: text(form, "name"), slug: text(form, "slug") };
  const fail = (error: string): NewProjectState => ({ error, values });
  if (!values.name) return fail("Give the project a name.");
  if (values.name.length > 80) return fail("Keep the name to 80 characters.");
  if (/[\u0000-\u001f\u007f]/.test(values.name)) return fail("The name cannot contain control characters.");
  if (!isProjectSlug(values.slug)) {
    return fail("The slug is 3 to 40 lowercase letters, digits and hyphens, starting and ending with a letter or digit.");
  }
  if (!isLive()) return fail(DEMO);

  const sent = await send<ProjectSummary>("POST", "/projects", values);
  if (!sent.ok) return fail(sent.message);
  redirect(`/p/${sent.data.slug}/setup`);
}
