"use client";

import { useEffect, useId, useRef, useState, type FormEvent } from "react";
import { IconTrash } from "@/components/icons";
import { revokeKey } from "@/lib/api/project-actions";

export function RevokeKeyButton({
  project,
  keyId,
  label,
  identifier,
  onRevoked,
}: {
  project: string;
  keyId: string;
  label: string;
  identifier: string;
  onRevoked: (label: string) => void;
}) {
  const [open, setOpen] = useState(false);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const dialogRef = useRef<HTMLDialogElement>(null);
  const keepRef = useRef<HTMLButtonElement>(null);
  const triggerRef = useRef<HTMLButtonElement>(null);
  const pendingRef = useRef(false);
  const ids = useId();

  useEffect(() => {
    const dialog = dialogRef.current;
    if (!dialog) return;
    if (open && !dialog.open) {
      dialog.showModal();
      keepRef.current?.focus();
    }
    if (!open && dialog.open) dialog.close();
  }, [open]);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (pendingRef.current) return;
    pendingRef.current = true;
    setPending(true);
    setError(null);
    try {
      const result = await revokeKey({ error: null, revoked: false }, new FormData(event.currentTarget));
      if (result.error) {
        setError(result.error);
        return;
      }
      setOpen(false);
      onRevoked(label);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "The key could not be revoked. Try again.");
    } finally {
      pendingRef.current = false;
      setPending(false);
    }
  }

  return (
    <>
      <button
        ref={triggerRef}
        type="button"
        onClick={(event) => {
          setError(null);
          triggerRef.current = event.currentTarget;
          setOpen(true);
        }}
        className="inline-flex items-center gap-1.5 rounded-md border border-transparent px-2 py-0.5 text-[12.5px] font-semibold text-ink-2 hover:border-bad hover:bg-[var(--bad-action-bg)] hover:text-bad focus-visible:border-bad focus-visible:bg-[var(--bad-action-bg)] focus-visible:text-bad"
      >
        <IconTrash size={14} />
        Revoke
      </button>

      <dialog
        ref={dialogRef}
        role="alertdialog"
        aria-modal="true"
        aria-labelledby={`${ids}-title`}
        aria-describedby={`${ids}-description`}
        className="confirm m-auto w-[min(440px,calc(100vw-2rem))] rounded-xl border border-rule bg-paper p-0 text-ink"
        onClose={() => {
          setOpen(false);
          requestAnimationFrame(() => triggerRef.current?.focus());
        }}
        onCancel={(event) => {
          if (pendingRef.current) event.preventDefault();
        }}
        onClick={(event) => {
          if (event.target === event.currentTarget && !pendingRef.current) setOpen(false);
        }}
      >
        <form onSubmit={submit} className="p-5">
          <h2 id={`${ids}-title`} className="text-[16px] font-bold text-ink">
            Revoke {label}?
          </h2>
          <p id={`${ids}-description`} className="mt-2 text-sm leading-5 text-ink-2">
            Any agent using this key will lose access immediately. This can&apos;t be undone. Key prefix:{" "}
            <span className="break-all font-mono text-ink">{identifier}</span>
          </p>
          {error && (
            <p role="alert" className="mt-3 rounded-md border border-bad bg-bad-bg px-3 py-2 text-sm text-ink">
              {error}
            </p>
          )}
          <input type="hidden" name="project" value={project} />
          <input type="hidden" name="key_id" value={keyId} />
          <div className="mt-5 flex flex-wrap justify-end gap-2">
            <button
              ref={keepRef}
              type="button"
              autoFocus
              disabled={pending}
              onClick={() => setOpen(false)}
              className="rounded-md border border-rule bg-paper px-3 py-1.5 text-[13px] font-semibold text-ink-2 hover:bg-paper-2 hover:text-ink disabled:cursor-not-allowed disabled:opacity-60"
            >
              Keep
            </button>
            <button
              type="submit"
              disabled={pending}
              className="inline-flex items-center gap-2 rounded-md border border-bad bg-bad px-3 py-1.5 text-[13px] font-semibold text-paper hover:bg-[var(--bad-action-hover)] disabled:cursor-not-allowed disabled:opacity-70"
            >
              {pending && <span aria-hidden className="size-3.5 animate-spin rounded-full border-2 border-current border-r-transparent" />}
              <IconTrash size={14} />
              {pending ? "Revoking…" : "Revoke now"}
            </button>
          </div>
        </form>
      </dialog>
    </>
  );
}
