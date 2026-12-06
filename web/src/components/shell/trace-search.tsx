"use client";

import { useRouter } from "next/navigation";
import { useState } from "react";
import { IconSearch } from "../icons";

/** A full 32-hex trace id opens the run; a shorter hex prefix searches the runs list. */
export function TraceSearch({ base }: { base: string }) {
  const router = useRouter();
  const [value, setValue] = useState("");
  const [error, setError] = useState<string | null>(null);

  return (
    <form
      role="search"
      className="relative"
      onSubmit={(e) => {
        e.preventDefault();
        const id = value.trim().toLowerCase();
        if (/^[0-9a-f]{32}$/.test(id)) router.push(`${base}/runs/${id}`);
        else if (/^[0-9a-f]{4,31}$/.test(id)) router.push(`${base}/runs?q=${id}`);
        else return setError("Enter a trace id: 32 hex characters, or at least 4 to search.");
        setError(null);
        setValue("");
      }}
    >
      <label htmlFor="trace-search" className="sr-only">
        Go to trace id
      </label>
      <IconSearch size={14} className="pointer-events-none absolute left-2.5 top-1/2 -translate-y-1/2 text-ink-3" />
      <input
        id="trace-search"
        value={value}
        onChange={(e) => setValue(e.target.value)}
        placeholder="Go to trace id"
        autoComplete="off"
        spellCheck={false}
        aria-invalid={error ? true : undefined}
        aria-describedby={error ? "trace-search-error" : undefined}
        className="w-56 rounded-md border border-rule bg-paper py-1 pl-8 pr-2 font-mono text-[12.5px] text-ink placeholder:font-sans placeholder:text-ink-3"
      />
      {error && (
        <p id="trace-search-error" role="alert" className="absolute right-0 top-full z-20 mt-1 w-72 rounded-md border border-bad/40 bg-paper p-2 text-[12.5px] text-bad shadow-sm">
          {error}
        </p>
      )}
    </form>
  );
}
