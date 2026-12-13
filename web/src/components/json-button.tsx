"use client";

import { downloadJson } from "@/lib/download";
import { IconDownload } from "./icons";

/** Downloads data that is already on the page; no extra request. */
export function JsonDownloadButton({ filename, data, label }: { filename: string; data: unknown; label: string }) {
  return (
    <button
      type="button"
      onClick={() => downloadJson(filename, data)}
      className="inline-flex items-center gap-1.5 rounded-md bg-ink px-2.5 py-1 text-[12.5px] font-semibold text-paper hover:opacity-90"
    >
      <IconDownload size={14} />
      {label}
    </button>
  );
}
