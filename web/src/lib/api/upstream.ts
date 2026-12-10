/**
 * Calls from this Next.js server to the ChainSight API on behalf of the signed-in browser.
 *
 * Not a "use server" module on purpose: nothing here may become a server action the browser can call.
 */
import { cookies, headers } from "next/headers";

export const SESSION_COOKIE = "cs_session"; // the API's cookie name, kept on this domain too

export function apiBase(): string {
  const base = process.env.CHAINSIGHT_API_URL;
  if (!base) throw new Error("Set CHAINSIGHT_API_URL when CHAINSIGHT_API_MODE=live");
  return base;
}

export async function sessionToken(): Promise<string | undefined> {
  return (await cookies()).get(SESSION_COOKIE)?.value;
}

/**
 * Headers the API's same-origin check and login throttle need, from the browser's request; null when the
 * request carries no Origin (browsers always send one on POST, so its absence is not a browser form).
 *
 * The client address is forwarded only when CHAINSIGHT_TRUST_FORWARDED_FOR=true, which says an edge
 * proxy in front of this server appends the real peer to X-Forwarded-For: its last entry is then the one
 * the edge wrote. Without such an edge the whole header is the browser's own, so it is not forwarded.
 */
export async function forwarded(): Promise<Record<string, string> | null> {
  const h = await headers();
  const origin = h.get("origin");
  if (!origin) return null;
  const ip =
    process.env.CHAINSIGHT_TRUST_FORWARDED_FOR === "true"
      ? h.get("x-forwarded-for")?.split(",").at(-1)?.trim()
      : undefined;
  return { origin, ...(ip ? { "x-forwarded-for": ip } : {}) };
}

/** Only same-site paths, so `?next=` cannot send someone to another site after signing in. */
export function safeNext(next: FormDataEntryValue | null): string {
  const value = typeof next === "string" ? next : "";
  // Browsers drop tabs and newlines inside URLs ("/\t/evil.com" becomes "//evil.com"), and read "\" as "/".
  if (!value.startsWith("/") || /[\u0000-\u001f\u007f\\]/.test(value)) return "/";
  const url = new URL(value, "http://dashboard.invalid");
  // "/.//evil.com" parses to the pathname "//evil.com", which the browser reads as another host.
  if (url.origin !== "http://dashboard.invalid" || url.pathname.startsWith("//")) return "/";
  return url.pathname + url.search + url.hash;
}

/** The session cookie the API set, and how long it lives. */
export function sessionFrom(res: Response): { value: string; maxAge?: number } | null {
  for (const header of res.headers.getSetCookie()) {
    const [pair, ...attrs] = header.split(";").map((s) => s.trim());
    const eq = pair.indexOf("=");
    if (eq < 1 || pair.slice(0, eq) !== SESSION_COOKIE) continue;
    const maxAge = Number(attrs.find((a) => a.toLowerCase().startsWith("max-age="))?.split("=")[1]);
    return { value: pair.slice(eq + 1), maxAge: Number.isFinite(maxAge) && maxAge > 0 ? maxAge : undefined };
  }
  return null;
}

/** The API's own formats, checked before an id goes into an upstream path ("." and ".." would reshape it). */
export const isProjectSlug = (s: string) => /^[a-z0-9][a-z0-9-]{1,38}[a-z0-9]$/.test(s);
export const isUuid = (s: string) => /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i.test(s);

export type Sent<T> = { ok: true; data: T } | { ok: false; message: string };

type ProblemBody = { title?: string; detail?: string; errors?: { loc: string[]; msg: string }[] };

/**
 * A change (POST or PATCH, JSON body) made with the signed-in user's session. A missing or expired
 * session goes to /login; every other failure comes back as a sentence the form can show.
 */
export async function send<T>(method: "POST" | "PATCH", path: string, body?: unknown): Promise<Sent<T>> {
  const { redirect } = await import("next/navigation");
  const session = await sessionToken();
  if (!session) return redirect("/login");
  const via = await forwarded();
  if (!via) return { ok: false, message: "Make this change from the ChainSight dashboard." };

  let res: Response;
  try {
    res = await fetch(`${apiBase()}/api/v1${path}`, {
      method,
      headers: {
        accept: "application/json",
        cookie: `${SESSION_COOKIE}=${session}`,
        ...(body === undefined ? {} : { "content-type": "application/json" }),
        ...via,
      },
      body: body === undefined ? undefined : JSON.stringify(body),
      cache: "no-store",
      signal: AbortSignal.timeout(15_000),
    });
  } catch {
    return { ok: false, message: "ChainSight's API did not answer. Reload the page to see whether the change was made." };
  }
  if (res.status === 401) return redirect("/login");
  if (res.ok) {
    try {
      return { ok: true, data: (await res.json()) as T };
    } catch {
      return { ok: false, message: "The API's answer was unreadable. Reload the page to see whether the change was made." };
    }
  }

  const problem = (await res.json().catch(() => null)) as ProblemBody | null;
  if (res.status === 403 && problem?.title !== "Cross-site request refused") {
    return { ok: false, message: "Only a project owner can make this change." };
  }
  if (res.status === 422 && problem?.errors?.length) {
    const fields = problem.errors.map((e) => `${e.loc.filter((l) => l !== "body").join(".") || "request"}: ${e.msg}`);
    return { ok: false, message: `Check the values. ${fields.join("; ")}.` };
  }
  return { ok: false, message: problem?.detail ?? problem?.title ?? `The change failed (API status ${res.status}).` };
}
