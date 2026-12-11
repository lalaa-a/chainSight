"use client";

import { useRouter } from "next/navigation";
import { useEffect, useRef, useState, useTransition } from "react";

const INTERVAL_MS = 3000;
const jittered = () => INTERVAL_MS * (0.8 + Math.random() * 0.4); // ±20%, so open tabs do not poll in lockstep

/**
 * Re-renders the page's server components every ~3 s while `active` and the tab is visible
 * (ui-backend-integration §5). The server reads the API afresh each time, so open drawers update too.
 * When `active` turns false (the run settled), `doneMessage` is announced politely.
 */
export function LiveRefresh({ active, doneMessage }: { active: boolean; doneMessage: string }) {
  const router = useRouter();
  const [, startTransition] = useTransition();
  const [announcement, setAnnouncement] = useState("");
  const wasActive = useRef(active);

  useEffect(() => {
    if (wasActive.current && !active) setAnnouncement(doneMessage);
    wasActive.current = active;
  }, [active, doneMessage]);

  useEffect(() => {
    if (!active) return;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const tick = () => {
      startTransition(() => router.refresh());
      timer = setTimeout(tick, jittered());
    };
    const onVisibility = () => {
      clearTimeout(timer);
      if (document.visibilityState === "visible") tick(); // catch up at once, then resume
    };
    if (document.visibilityState === "visible") timer = setTimeout(tick, jittered());
    document.addEventListener("visibilitychange", onVisibility);
    return () => {
      clearTimeout(timer);
      document.removeEventListener("visibilitychange", onVisibility);
    };
  }, [active, router]);

  return (
    <p aria-live="polite" className="sr-only">
      {announcement}
    </p>
  );
}
