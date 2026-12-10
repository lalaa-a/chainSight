"use client";

import { useActionState, useRef } from "react";
import { signIn, type SignInState } from "@/lib/api/session";

const field =
  "mt-1 block w-full rounded-md border border-rule bg-paper px-3 py-2 text-[14px] text-ink placeholder:text-ink-3 aria-[invalid=true]:border-bad";

type Demo = { email: string; password: string };

export function SignInForm({ next, demo }: { next: string; demo?: Demo }) {
  const [state, action, pending] = useActionState<SignInState, FormData>(signIn, { error: null, email: "" });
  const form = useRef<HTMLFormElement>(null);

  function signInAsDemo() {
    const el = form.current;
    if (!el || !demo) return;
    (el.elements.namedItem("email") as HTMLInputElement).value = demo.email;
    (el.elements.namedItem("password") as HTMLInputElement).value = demo.password;
    el.requestSubmit();
  }

  return (
    <form ref={form} action={action} className="space-y-4" noValidate>
      <input type="hidden" name="next" value={next} />
      <div>
        <label htmlFor="email" className="block text-[13px] font-semibold text-ink">
          Email
        </label>
        <input
          id="email"
          name="email"
          type="email"
          autoComplete="username"
          required
          defaultValue={state.email}
          aria-invalid={state.error ? true : undefined}
          aria-describedby={state.error ? "sign-in-error" : undefined}
          className={field}
        />
      </div>
      <div>
        <label htmlFor="password" className="block text-[13px] font-semibold text-ink">
          Password
        </label>
        <input
          id="password"
          name="password"
          type="password"
          autoComplete="current-password"
          required
          aria-invalid={state.error ? true : undefined}
          aria-describedby={state.error ? "sign-in-error" : undefined}
          className={field}
        />
      </div>
      {state.error && (
        <p id="sign-in-error" role="alert" className="rounded-md border border-bad/40 bg-paper p-2.5 text-[13px] text-bad">
          {state.error}
        </p>
      )}
      <button
        type="submit"
        disabled={pending}
        className="w-full rounded-md bg-ink px-3 py-2 text-[14px] font-semibold text-paper hover:opacity-90 disabled:opacity-60"
      >
        {pending ? "Signing in…" : "Sign in"}
      </button>
      {demo && (
        <div className="rounded-xl border border-dashed border-ink-3 p-4 text-[13px] text-ink-2">
          <p className="font-semibold text-ink">Demo account</p>
          <dl className="mt-2 grid grid-cols-[auto_1fr] gap-x-3 gap-y-1">
            <dt>Email</dt>
            <dd className="font-mono text-ink">{demo.email}</dd>
            <dt>Password</dt>
            <dd className="font-mono text-ink">{demo.password}</dd>
          </dl>
          <button
            type="button"
            onClick={signInAsDemo}
            disabled={pending}
            className="mt-3 rounded-md border border-rule bg-paper px-3 py-1.5 text-[13px] font-semibold text-ink hover:border-ink-3 disabled:opacity-60"
          >
            Use the demo account
          </button>
        </div>
      )}
    </form>
  );
}
