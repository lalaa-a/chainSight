import type { RunSummary } from "@/lib/api/types";
import { cx } from "@/lib/cx";
import { FLAGGED_HOP_LABEL } from "@/lib/labels";

const STEP = 22;

/**
 * The chain in miniature: hollow rings for agents (their word), a solid square
 * for each tool (its record). The flagged hop is cut (authority lost), violet
 * (credential forwarded) or broken (chain broken).
 */
export function MiniChain({ run }: { run: Pick<RunSummary, "chain" | "tools" | "flagged_hop"> }) {
  const { chain, tools, flagged_hop: flagged } = run;
  const names = [...chain, ...tools];
  if (!names.length) return null;
  const width = 12 + (names.length - 1) * STEP;
  const flaggedIndex = flagged
    ? chain.findIndex((a, i) => a === flagged.from_agent && chain[i + 1] === flagged.to_agent)
    : -1;
  const description = `${names.join(" to ")}${
    flagged ? `; ${FLAGGED_HOP_LABEL[flagged.reason]} between ${flagged.from_agent} and ${flagged.to_agent}` : ""
  }`;

  return (
    <div className="flex items-center gap-2">
      <svg width={width} height={16} viewBox={`0 0 ${width} 16`} role="img" aria-label={description} className="shrink-0">
        <title>{description}</title>
        {names.slice(0, -1).map((_, i) => {
          const x1 = 6 + i * STEP + 5;
          const x2 = 6 + (i + 1) * STEP - 5;
          const isFlagged = i === flaggedIndex;
          if (isFlagged && flagged?.reason === "chain_broken") {
            return <line key={i} x1={x1} x2={x2} y1={8} y2={8} className="stroke-ink-3" strokeWidth={2} strokeDasharray="2 3" />;
          }
          return (
            <g key={i}>
              <line
                x1={x1}
                x2={x2}
                y1={8}
                y2={8}
                strokeWidth={2.5}
                className={isFlagged ? (flagged?.reason === "authority_lost" ? "stroke-bad" : "stroke-flag") : "stroke-lane"}
              />
              {isFlagged && flagged?.reason === "authority_lost" && (
                <path d={`M${(x1 + x2) / 2 - 2} 13 L${(x1 + x2) / 2 + 2} 3`} className="stroke-bad" strokeWidth={2} />
              )}
            </g>
          );
        })}
        {names.map((n, i) =>
          i < chain.length ? (
            <circle key={n + i} cx={6 + i * STEP} cy={8} r={4.2} className="fill-paper stroke-lane" strokeWidth={2} />
          ) : (
            <rect key={n + i} x={6 + i * STEP - 4.5} y={3.5} width={9} height={9} rx={2} className="fill-lane" />
          ),
        )}
      </svg>
      {flagged && (
        <span className={cx("whitespace-nowrap text-[12px] font-semibold", flagged.reason === "authority_lost" ? "text-bad" : flagged.reason === "credential_forwarded" ? "text-flag" : "text-ink-3")}>
          {FLAGGED_HOP_LABEL[flagged.reason]}
        </span>
      )}
    </div>
  );
}
