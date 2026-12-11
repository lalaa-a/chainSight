"use client";

import { useEffect, useRef, useState } from "react";
import { useFormStatus } from "react-dom";
import { signOut } from "@/lib/api/session";

function SignOutSubmit() {
  const { pending } = useFormStatus();
  return (
    <button
      type="submit"
      disabled={pending}
      className="rounded-md border border-bad px-3 py-1.5 text-[13px] font-semibold text-bad disabled:opacity-60"
    >
      {pending ? "Signing out…" : "Sign out"}
    </button>
  );
}

/** Ends the session: the API's in live mode, the demo account's in the sample-data demo. */
export function SignOutButton() {
  const [open, setOpen] = useState(false);
  const dialogRef = useRef<HTMLDialogElement>(null);

  useEffect(() => {
    const dialog = dialogRef.current;
    if (!dialog) return;
    if (open && !dialog.open) dialog.showModal();
    if (!open && dialog.open) dialog.close();
  }, [open]);

  return (
    <>
      <button
        type="button"
        onClick={() => setOpen(true)}
        className="h-(--control-height) whitespace-nowrap rounded-md px-2.5 text-[13px] font-semibold text-ink-2 hover:bg-bad-bg hover:text-bad hover:inset-ring hover:inset-ring-bad"
      >
        Sign out
      </button>

      <dialog
        ref={dialogRef}
        aria-labelledby="sign-out-title"
        className="confirm m-auto w-[min(420px,calc(100vw-2rem))] rounded-xl border border-rule bg-paper p-0 text-ink"
        onClose={() => setOpen(false)}
        onClick={(e) => {
          if (e.target === e.currentTarget) setOpen(false);
        }}
      >
        <form action={signOut} className="p-5">
          <h2 id="sign-out-title" className="text-[16px] font-bold text-ink">
            Sign out of ChainSight?
          </h2>
          <p className="mt-1 text-[13.5px] text-ink-2">You will need to sign in again to view projects and runs.</p>
          <div className="mt-4 flex justify-end gap-2">
            <button
              type="button"
              onClick={() => setOpen(false)}
              className="rounded-md border border-rule px-3 py-1.5 text-[13px] font-semibold text-ink-2 hover:text-ink"
            >
              Cancel
            </button>
            <SignOutSubmit />
          </div>
        </form>
      </dialog>
    </>
  );
}
