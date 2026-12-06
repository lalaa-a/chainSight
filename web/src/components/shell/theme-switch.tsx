"use client";

import { useId, useSyncExternalStore } from "react";
import { cx } from "@/lib/cx";
import { IconMonitor, IconMoon, IconSun } from "../icons";

type Theme = "light" | "dark" | "system";

/** localStorage key; also read by THEME_SCRIPT before the first paint. */
const KEY = "chainsight-theme";
const CHANGE = "chainsight-theme-change";

/**
 * Runs in <head> before the page paints, so a saved choice never flashes the
 * other theme. "system" is stored as no key: globals.css then follows the device.
 */
export const THEME_SCRIPT = `try{var t=localStorage.getItem("${KEY}");if(t==="light"||t==="dark")document.documentElement.dataset.theme=t}catch(e){}`;

const OPTIONS = [
  { value: "light", label: "Light", Icon: IconSun },
  { value: "dark", label: "Dark", Icon: IconMoon },
  { value: "system", label: "System", Icon: IconMonitor },
] as const;

function readTheme(): Theme {
  try {
    const t = localStorage.getItem(KEY);
    return t === "light" || t === "dark" ? t : "system";
  } catch {
    return "system";
  }
}

function applyTheme(theme: Theme) {
  const root = document.documentElement;
  if (theme === "system") delete root.dataset.theme;
  else root.dataset.theme = theme;
}

function setTheme(theme: Theme) {
  try {
    if (theme === "system") localStorage.removeItem(KEY);
    else localStorage.setItem(KEY, theme);
  } catch {
    // Storage blocked: the choice still applies until the page is left.
  }
  applyTheme(theme);
  window.dispatchEvent(new Event(CHANGE));
}

function subscribe(onChange: () => void) {
  // A choice made in another tab arrives as a storage event.
  const onStorage = (e: StorageEvent) => {
    if (e.key !== KEY && e.key !== null) return;
    applyTheme(readTheme());
    onChange();
  };
  window.addEventListener("storage", onStorage);
  window.addEventListener(CHANGE, onChange);
  return () => {
    window.removeEventListener("storage", onStorage);
    window.removeEventListener(CHANGE, onChange);
  };
}

export function ThemeSwitch({ className }: { className?: string }) {
  const name = useId();
  // The server cannot know the stored choice; React re-renders with it after hydration.
  const theme = useSyncExternalStore(subscribe, readTheme, () => "system" as Theme);
  return (
    <fieldset className={cx("flex shrink-0 gap-0.5 rounded-md border border-rule bg-paper p-0.5", className)}>
      <legend className="sr-only">Theme</legend>
      {OPTIONS.map(({ value, label, Icon }) => (
        <label
          key={value}
          title={label}
          className={cx(
            "relative flex size-7 cursor-pointer items-center justify-center rounded text-ink-3 hover:text-ink",
            "has-checked:bg-ink has-checked:text-paper",
            "has-focus-visible:outline-2 has-focus-visible:outline-offset-1 has-focus-visible:outline-link",
          )}
        >
          <input
            type="radio"
            name={name}
            value={value}
            checked={theme === value}
            onChange={() => setTheme(value)}
            className="sr-only"
          />
          <Icon size={15} />
          <span className="sr-only">{label}</span>
        </label>
      ))}
    </fieldset>
  );
}
