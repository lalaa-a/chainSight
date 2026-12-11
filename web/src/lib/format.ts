/** Deterministic formatting (UTC) so server and client render the same text. */

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
const pad = (n: number, w = 2) => String(n).padStart(w, "0");

export function time(isoString: string, withSeconds = true): string {
  const d = new Date(isoString);
  const hm = `${pad(d.getUTCHours())}:${pad(d.getUTCMinutes())}`;
  return withSeconds ? `${hm}:${pad(d.getUTCSeconds())}` : hm;
}

export function preciseTime(isoString: string): string {
  const d = new Date(isoString);
  return `${time(isoString)}.${pad(d.getUTCMilliseconds(), 3)}`;
}

export function day(isoString: string): string {
  const d = new Date(isoString);
  return `${d.getUTCDate()} ${MONTHS[d.getUTCMonth()]}`;
}

export function dayWithYear(isoString: string): string {
  const d = new Date(isoString);
  return `${day(isoString)} ${d.getUTCFullYear()}`;
}

/** One UTC format for detail views: "6 Dec 2026, 09:12 UTC". */
export function dateTime(isoString: string, withSeconds = false): string {
  return `${dayWithYear(isoString)}, ${time(isoString, withSeconds)} UTC`;
}

export function duration(ms: number | null): string {
  if (ms === null) return "running";
  if (ms < 1000) return `${ms} ms`;
  const s = ms / 1000;
  return s < 60 ? `${s.toFixed(1)} s` : `${Math.floor(s / 60)} min ${Math.round(s % 60)} s`;
}

export function gapMs(fromIso: string, toIso: string): number {
  return Date.parse(toIso) - Date.parse(fromIso);
}

export const shortId = (id: string, n = 8) => (id.length > n ? id.slice(0, n) : id);

export function plural(n: number, one: string, many = `${one}s`): string {
  return `${n} ${n === 1 ? one : many}`;
}

/** "a, b and c" */
export function list(items: string[]): string {
  if (items.length <= 1) return items.join("");
  return `${items.slice(0, -1).join(", ")} and ${items[items.length - 1]}`;
}
