"use client";

import { useRef, useState, type KeyboardEvent } from "react";
import { cx } from "@/lib/cx";
import { CopyButton } from "../copy-button";

export interface Snippet {
  id: string;
  label: string;
  code: string;
  note?: string;
}

export function CodeBlock({ code, label }: { code: string; label: string }) {
  return (
    <div className="relative">
      <pre
        aria-label={label}
        tabIndex={0}
        className="overflow-x-auto rounded-lg border border-rule bg-paper-2 py-3 pl-4 pr-24 font-mono text-[12.5px] leading-relaxed text-ink"
      >
        <code>{code}</code>
      </pre>
      <CopyButton value={code} srLabel={label} className="absolute right-2 top-2 px-1.5 py-0.5" />
    </div>
  );
}

export function SnippetTabs({ snippets, name }: { snippets: Snippet[]; name: string }) {
  const [active, setActive] = useState(0);
  const refs = useRef<(HTMLButtonElement | null)[]>([]);

  function onKey(e: KeyboardEvent<HTMLButtonElement>, i: number) {
    const delta = e.key === "ArrowRight" ? 1 : e.key === "ArrowLeft" ? -1 : 0;
    if (!delta) return;
    e.preventDefault();
    const next = (i + delta + snippets.length) % snippets.length;
    setActive(next);
    refs.current[next]?.focus();
  }

  const s = snippets[active];
  return (
    <div>
      <div role="tablist" aria-label={name} className="mb-2 flex gap-1">
        {snippets.map((sn, i) => (
          <button
            key={sn.id}
            ref={(el) => {
              refs.current[i] = el;
            }}
            id={`${name}-tab-${sn.id}`}
            role="tab"
            type="button"
            aria-selected={i === active}
            aria-controls={`${name}-panel`}
            tabIndex={i === active ? 0 : -1}
            onClick={() => setActive(i)}
            onKeyDown={(e) => onKey(e, i)}
            className={cx(
              "rounded-md px-2.5 py-1 text-[13px] font-semibold",
              i === active ? "bg-ink text-paper" : "text-ink-2 hover:bg-paper-2",
            )}
          >
            {sn.label}
          </button>
        ))}
      </div>
      <div role="tabpanel" id={`${name}-panel`} aria-labelledby={`${name}-tab-${s.id}`}>
        <CodeBlock code={s.code} label={`${s.label} snippet`} />
        {s.note && <p className="mt-2 text-[12.5px] text-ink-2">{s.note}</p>}
      </div>
    </div>
  );
}
