"use client";

import { useRef, useState } from "react";
import { cx } from "@/lib/cx";
import { IconCheck, IconCopy, IconLink } from "./icons";

/**
 * Copies `value`, or the current page URL when `value` is omitted (so a copied
 * link keeps an open drawer's `?hop=` / `?step=`).
 */
export function CopyButton({
  value,
  label = "Copy",
  copiedLabel = "Copied",
  srLabel,
  icon = "copy",
  iconOnly = false,
  className,
}: {
  value?: string;
  label?: string;
  copiedLabel?: string;
  srLabel?: string;
  icon?: "copy" | "link";
  iconOnly?: boolean;
  className?: string;
}) {
  const [copied, setCopied] = useState(false);
  const timer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);

  async function copy() {
    try {
      await navigator.clipboard.writeText(value ?? window.location.href);
      setCopied(true);
      clearTimeout(timer.current);
      timer.current = setTimeout(() => setCopied(false), 2000);
    } catch {
      // Clipboard blocked (permissions or insecure context): leave the label unchanged.
    }
  }

  const Icon = copied ? IconCheck : icon === "link" ? IconLink : IconCopy;
  return (
    <button
      type="button"
      onClick={copy}
      title={iconOnly ? label : undefined}
      className={cx(
        "inline-flex items-center gap-1.5 rounded-md border border-rule bg-paper px-2 py-1 text-[12.5px] font-semibold text-ink-2 hover:border-ink-3 hover:text-ink",
        className,
      )}
    >
      <Icon size={14} />
      <span aria-live="polite" className={iconOnly ? "sr-only" : undefined}>
        {copied ? copiedLabel : label}
        {srLabel && !copied && <span className="sr-only"> {srLabel}</span>}
      </span>
    </button>
  );
}
