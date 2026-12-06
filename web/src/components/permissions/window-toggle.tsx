"use client";

import { usePathname, useRouter } from "next/navigation";
import { useTransition } from "react";
import { cx } from "@/lib/cx";

const OPTIONS = [
  { value: "7d", label: "7 days" },
  { value: "30d", label: "30 days" },
] as const;

export function WindowToggle({ value }: { value: "7d" | "30d" }) {
  const router = useRouter();
  const pathname = usePathname();
  const [pending, startTransition] = useTransition();
  return (
    <fieldset className="flex items-center gap-2" aria-busy={pending}>
      <legend className="sr-only">Time window</legend>
      <span aria-hidden className="text-[13px] text-ink-2">
        Window
      </span>
      <div className="flex rounded-lg border border-rule bg-paper p-1">
        {OPTIONS.map((o) => (
          <label
            key={o.value}
            className={cx(
              "cursor-pointer rounded-md px-2.5 py-1 text-[13px] font-semibold has-[:focus-visible]:outline-2 has-[:focus-visible]:outline-link",
              value === o.value ? "bg-ink text-paper" : "text-ink-2 hover:bg-paper-2",
            )}
          >
            <input
              type="radio"
              name="window"
              value={o.value}
              checked={value === o.value}
              onChange={() => startTransition(() => router.replace(`${pathname}?window=${o.value}`, { scroll: false }))}
              className="sr-only"
            />
            {o.label}
          </label>
        ))}
      </div>
    </fieldset>
  );
}
