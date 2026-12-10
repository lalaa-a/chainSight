"use server";
/**
 * Sign-in and sign-out through the API (query-api §13; ADR-0010, ADR-0016).
 *
 * The browser only talks to this Next.js server. The session cookie the API issues is copied onto the
 * dashboard's own domain (httpOnly), and `live()` in client.ts forwards it back to the API.
 */
import { cookies } from "next/headers";
import { redirect } from "next/navigation";
import { DEMO_EMAIL, DEMO_PASSWORD, DEMO_SESSION } from "@/lib/demo-account";
import { apiBase, forwarded, safeNext, SESSION_COOKIE, sessionFrom } from "./upstream";

export type SignInState = { error: string | null; email: string };

export async function signIn(_: SignInState, form: FormData): Promise<SignInState> {
  const email = String(form.get("email") ?? "").trim();
  const password = String(form.get("password") ?? "");
  if (!email || !password) return { error: "Enter your email and password.", email };
  if (process.env.CHAINSIGHT_API_MODE !== "live") return demoSignIn(email, password, form.get("next"));

  const via = await forwarded();
  if (!via) return { error: "Sign in from the ChainSight sign-in page.", email };
  let res: Response;
  try {
    res = await fetch(`${apiBase()}/api/v1/auth/login`, {
      method: "POST",
      headers: { "content-type": "application/json", accept: "application/json", ...via },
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
  const via = await forwarded();
  if (token && via && process.env.CHAINSIGHT_API_MODE === "live") {
    // Ends the session on the server too; the cookie goes either way.
    await fetch(`${apiBase()}/api/v1/auth/logout`, {
      method: "POST",
      headers: { cookie: `${SESSION_COOKIE}=${token}`, ...via },
      cache: "no-store",
    }).catch(() => undefined);
  }
  store.delete(SESSION_COOKIE);
  redirect("/login");
}
