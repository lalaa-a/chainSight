/**
 * Deterministic identifiers for fixtures, so every build renders the same data.
 * Not cryptographic: real IDs come from the SDKs (docs/architecture/domain-model.md §1).
 */
function fnv1a(input: string): number {
  let h = 0x811c9dc5;
  for (let i = 0; i < input.length; i++) {
    h ^= input.charCodeAt(i);
    h = Math.imul(h, 0x01000193) >>> 0;
  }
  return h >>> 0;
}

/** murmur3 finaliser: FNV alone leaves near-identical seeds with look-alike output. */
function fmix32(h: number): number {
  h ^= h >>> 16;
  h = Math.imul(h, 0x85ebca6b);
  h ^= h >>> 13;
  h = Math.imul(h, 0xc2b2ae35);
  h ^= h >>> 16;
  return h >>> 0;
}

export function hex(seed: string, length: number): string {
  let out = "";
  for (let i = 0; out.length < length; i++) {
    out += fmix32(fnv1a(`${seed}#${i}`)).toString(16).padStart(8, "0");
  }
  return out.slice(0, length);
}

/** UUIDv7-shaped id whose time prefix is `atMs`. */
export function uuid7(seed: string, atMs: number): string {
  const ts = atMs.toString(16).padStart(12, "0").slice(-12);
  const r = hex(seed, 20);
  const variant = (8 + (parseInt(r[3], 16) & 3)).toString(16);
  return `${ts.slice(0, 8)}-${ts.slice(8)}-7${r.slice(0, 3)}-${variant}${r.slice(4, 7)}-${r.slice(7, 19)}`;
}

export const fingerprint = (seed: string) => `fp_${hex(seed, 20)}`;
