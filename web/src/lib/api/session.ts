"use server";
/**
 * Sign-in and sign-out through the API (query-api §13; ADR-0010, ADR-0016).
 *
 * The browser only talks to this Next.js server. The session cookie the API issues is copied onto the
 * dashboard's own domain (httpOnly), and `live()` in client.ts forwards it back to the API.
 */
import { cookies, headers } from "next/headers";
import { redirect } from "next/navigation";
import { DEMO_EMAIL, DEMO_PASSWORD, DEMO_SESSION } from "@/lib/demo-account";

const SESSION_COOKIE = "cs_session"; // the API's cookie name, kept on this domain too

export type SignInState = { error: string | null; email: string };

function apiBase(): string {
  const base = process.env.CHAINSIGHT_API_URL;
  if (!base) throw new Error("Set CHAINSIGHT_API_URL when CHAINSIGHT_API_MODE=live");
  return base;
}

/** Headers the API's same-origin check and login throttle need, from the browser's request. */
async function forwarded(): Promise<Record<string, string>> {
  const h = await headers();
  const origin = h.get("origin") ?? process.env.CHAINSIGHT_PUBLIC_ORIGIN ?? "";
  const ip = h.get("x-forwarded-for")?.split(",")[0]?.trim();
  return { origin, ...(ip ? { "x-forwarded-for": ip } : {}) };
}

/** Only same-site paths, so `?next=` cannot send someone to another site after signing in. */
function safeNext(next: FormDataEntryValue | null): string {
  const value = typeof next === "string" ? next : "";
  return value.startsWith("/") && !value.startsWith("//") && !value.startsWith("/\\") ? value : "/";
}

function sessionFrom(res: Response): { value: string; maxAge?: number } | null {
  for (const header of res.headers.getSetCookie()) {
    const [pair, ...attrs] = header.split(";").map((s) => s.trim());
    const eq = pair.indexOf("=");
    if (pair.slice(0, eq) !== SESSION_COOKIE) continue;
    const maxAge = attrs.find((a) => a.toLowerCase().startsWith("max-age="));
    return { value: pair.slice(eq + 1), maxAge: maxAge ? Number(maxAge.split("=")[1]) : undefined };
  }
  return null;
}

export async function signIn(_: SignInState, form: FormData): Promise<SignInState> {
  const email = String(form.get("email") ?? "").trim();
  const password = String(form.get("password") ?? "");
  if (!email || !password) return { error: "Enter your email and password.", email };
  if (process.env.CHAINSIGHT_API_MODE !== "live") return demoSignIn(email, password, form.get("next"));

  let res: Response;
  try {
    res = await fetch(`${apiBase()}/api/v1/auth/login`, {
      method: "POST",
      headers: { "content-type": "application/json", accept: "application/json", ...(await forwarded()) },
      body: JSON.stringify({ email, password }),
      cache: "no-store",
    });
  } catch {
    return { error: "ChainSight's API is not reachable. Try again in a moment.", email };
  }
  if (res.status === 401) return { error: "The email or password is incorrect.", email };
  if (res.status === 429) {
    const wait = res.headers.get("retry-after");
    return { error: `Too many attempts. Try again${wait ? ` in ${wait} seconds` : " later"}.`, email };
  }
  const session = res.ok ? sessionFrom(res) : null;
  if (!session) return { error: `Sign-in failed (status ${res.status}). Try again.`, email };

  (await cookies()).set(SESSION_COOKIE, session.value, {
    httpOnly: true,
    sameSite: "lax",
    secure: process.env.NODE_ENV === "production",
    path: "/",
    maxAge: session.maxAge,
  });
  redirect(safeNext(form.get("next")));
}

/** Sample-data demo: one published account, so the demo signs in like the product does. */
async function demoSignIn(email: string, password: string, next: FormDataEntryValue | null): Promise<SignInState> {
  if (email.toLowerCase() !== DEMO_EMAIL || password !== DEMO_PASSWORD) {
    return { error: "The email or password is incorrect.", email };
  }
  (await cookies()).set(SESSION_COOKIE, DEMO_SESSION, {
    httpOnly: true,
    sameSite: "lax",
    secure: process.env.NODE_ENV === "production",
    path: "/",
    maxAge: 60 * 60 * 24 * 7,
  });
  redirect(safeNext(next));
}

export async function signOut(): Promise<void> {
  const store = await cookies();
  const token = store.get(SESSION_COOKIE)?.value;
  if (token && process.env.CHAINSIGHT_API_MODE === "live") {
    // Ends the session on the server too; the cookie goes either way.
    await fetch(`${apiBase()}/api/v1/auth/logout`, {
      method: "POST",
      headers: { cookie: `${SESSION_COOKIE}=${token}`, ...(await forwarded()) },
      cache: "no-store",
    }).catch(() => undefined);
  }
  store.delete(SESSION_COOKIE);
  redirect("/login");
}
