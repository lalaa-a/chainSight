"use client";

import { useEffect, useRef, type CSSProperties, type ReactNode } from "react";
import { IconX } from "../icons";

/**
 * Right-hand drawer on a native modal <dialog>: focus containment, inert
 * background and Esc come from the browser. Focus moves to the title on open
 * and whenever the content changes; the browser returns it to the opener.
 */
export function Drawer({
  open,
  contentKey,
  width,
  onClose,
  children,
}: {
  open: boolean;
  contentKey: string | null;
  width: number;
  onClose: () => void;
  children: ReactNode;
}) {
  const ref = useRef<HTMLDialogElement>(null);

  useEffect(() => {
    const dialog = ref.current;
    if (!dialog) return;
    if (open && !dialog.open) dialog.showModal();
    if (!open && dialog.open) dialog.close();
    if (open) dialog.querySelector<HTMLElement>("[data-drawer-title]")?.focus();
  }, [open, contentKey]);

  return (
    <dialog
      ref={ref}
      className="drawer"
      aria-labelledby="drawer-title"
      style={{ "--drawer-w": `${width}px` } as CSSProperties}
      onClose={() => {
        if (open) onClose();
      }}
      onClick={(e) => {
        // A click on the dialog box itself, not its content, is a click on the backdrop.
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <div className="relative min-h-full">
        <div className="sticky top-0 z-20 flex items-center justify-between gap-3 border-b border-rule-2 bg-paper/95 px-4 py-1.5 backdrop-blur">
          <span className="text-[12.5px] font-semibold text-ink-3">Details</span>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close details"
            className="inline-flex size-8 items-center justify-center rounded-md border border-rule bg-paper text-ink-2 hover:border-ink-3 hover:bg-paper-2 hover:text-ink focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-link"
          >
            <IconX size={16} />
          </button>
        </div>
        {children}
      </div>
    </dialog>
  );
}
