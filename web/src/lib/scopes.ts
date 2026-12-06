export const unique = <T>(items: Iterable<T>): T[] => [...new Set(items)];

const escapeRe = (s: string) => s.replace(/[.+?^${}()|[\]\\]/g, "\\$&");

/** Settings patterns such as "hr:*" or "*:admin"; `*` matches any run of characters. */
export function isSensitive(scope: string, patterns: readonly string[]): boolean {
  return patterns.some((p) => new RegExp(`^${p.split("*").map(escapeRe).join(".*")}$`).test(scope));
}
