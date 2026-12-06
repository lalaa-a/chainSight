import { API_MODE } from "@/lib/api/client";

/** The only sample-data marker (ui-spec section 3). Hidden in live mode. */
export function ModeBadge() {
  if (API_MODE !== "mock") return null;
  return (
    <span
      className="inline-flex items-center gap-1.5 whitespace-nowrap rounded-md border border-dashed border-ink-3 px-2 py-0.5 text-[12px] text-ink-2"
      title="Every run, key and agent on these screens comes from typed fixtures, not a live API."
    >
      <span className="font-semibold text-ink">Prototype</span>
      synthetic data
    </span>
  );
}
