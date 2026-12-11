import type { ReactNode } from "react";
import {
  BYPASS_DY,
  TOOL_ICON_DX,
  TOOL_TEXT_DX,
  TOOL_W,
  type AuthorityMapModel,
  type MapCell,
  type MapColumn,
  type MapHop,
  type MapStation,
} from "@/lib/authority-map";
import type { StepOutcome, Verdict } from "@/lib/api/types";
import { cx } from "@/lib/cx";
import { CLAIM_LABEL, OUTCOME_LABEL, VERDICT_LABEL } from "@/lib/labels";
import { DrawerLink } from "./drawer-link";

const VERDICT_STROKE: Record<Verdict, string> = {
  verified: "stroke-ok",
  contradicted: "stroke-bad",
  unverified: "stroke-warn",
  indeterminate: "stroke-unk",
};
const VERDICT_TEXT: Record<Verdict, string> = {
  verified: "fill-ok",
  contradicted: "fill-bad",
  unverified: "fill-warn",
  indeterminate: "fill-unk",
};
const VERDICT_WORDS: Record<Verdict, string> = {
  verified: "verified",
  contradicted: "contradicted",
  unverified: "unverified",
  indeterminate: "no evidence either way",
};
const OUTCOME_TEXT: Record<StepOutcome, string> = {
  succeeded: "fill-ok",
  denied: "fill-bad",
  failed: "fill-bad",
  unknown: "fill-unk",
};

/**
 * Authority as a metro map: scopes are lines running from the user through
 * each agent to the tool. See lib/authority-map.ts for the model.
 */
export function AuthorityMap({ model: m, running }: { model: AuthorityMapModel; running: boolean }) {
  const railTop = m.laneTop - 20;
  const railHeight = m.laneBottom - m.laneTop + 40;
  return (
    <figure className="m-0">
      <div className="relative overflow-x-auto">
        <svg
          viewBox={`0 0 ${m.width} ${m.height}`}
          width="100%"
          className="block min-w-[820px]"
          role="group"
          aria-label="Authority map: which scopes travelled from the user through each agent to the tool, and what the tool recorded"
        >
          <defs>
            <pattern id="am-hatch" width="5" height="5" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">
              <rect width="5" height="5" className="fill-unk-bg" />
              <line x1="0" y1="0" x2="0" y2="5" className="stroke-unk" strokeWidth="1.8" strokeOpacity="0.5" />
            </pattern>
          </defs>

          {/* Tool cards: solid, because a tool record is evidence. */}
          {m.tools.map((t) => (
            <g key={t.name}>
              <rect x={t.x} y={4} width={t.width} height={m.laneBottom + 30} rx={14} className="fill-exhibit stroke-exhibit-rule" />
              <text x={t.x + 18} y={28} className="fill-ink text-[14px] font-bold">
                {t.name}
              </text>
              <text x={t.x + 18} y={46} className="fill-ink-2 text-[11.5px]">
                tool records
              </text>
            </g>
          ))}

          {/* Lane guides and labels */}
          {m.lanes.map((l) => (
            <g key={l.scope}>
              <line x1={m.gutter - 4} x2={m.tools[0]?.x ?? m.width} y1={l.y} y2={l.y} className="stroke-rule-2" strokeWidth={1} />
              <text x={8} y={l.y} dominantBaseline="central" className="fill-ink-2 font-mono text-[12.5px]">
                {l.label !== l.scope && <title>{l.scope}</title>}
                {l.label}
              </text>
              {l.sensitive && (
                <g transform={`translate(${m.gutter - 22} ${l.y - 7})`} className="stroke-ink-3" fill="none" strokeWidth={1.4}>
                  <title>Sensitive scope</title>
                  <rect x="1.5" y="6" width="11" height="8" rx="1.8" />
                  <path d="M4 6V4.2a3 3 0 0 1 6 0V6" />
                </g>
              )}
            </g>
          ))}

          {/* Station rails: one per principal and agent */}
          {m.columns.map((c) => (
            <rect key={c.key} x={c.x - 12} y={railTop} width={24} height={railHeight} rx={12} className="fill-paper-2 stroke-rule" />
          ))}

          {/* Lines */}
          {m.segments.map((s) => (
            <line
              key={s.key}
              x1={s.x1}
              x2={s.x2}
              y1={s.y}
              y2={s.y}
              strokeLinecap="round"
              strokeWidth={s.tone === "ghost" ? 1.6 : 3.5}
              strokeDasharray={s.tone === "ghost" ? "3 5" : s.dashed ? "7 6" : undefined}
              className={s.tone === "flag" ? "stroke-flag" : s.tone === "ghost" ? "stroke-bad" : "stroke-lane"}
            />
          ))}
          {/* An earlier agent's own tool call: runs below the lane, past the later agents */}
          {m.bypasses.map((b) => (
            <path
              key={b.key}
              d={`M ${b.x1} ${b.y} V ${b.y + BYPASS_DY} H ${b.x2 - BYPASS_DY} L ${b.x2} ${b.y}`}
              fill="none"
              strokeWidth={3.5}
              strokeLinecap="round"
              strokeLinejoin="round"
              className="stroke-lane"
            />
          ))}

          {/* Where a hop dropped a scope */}
          {m.ends.map((e) =>
            e.needed ? (
              <g key={e.key}>
                <title>{`${e.scope} was removed here and a later step still needed it`}</title>
                <g className="stroke-bad" strokeWidth={2.6} strokeLinecap="round">
                  <line x1={e.x - 2} y1={e.y + 9} x2={e.x + 4} y2={e.y - 9} />
                  <line x1={e.x + 6} y1={e.y + 9} x2={e.x + 12} y2={e.y - 9} />
                </g>
                <text x={e.x + 18} y={e.y - 9} className="fill-bad text-[11px] font-bold">
                  still needed
                </text>
              </g>
            ) : (
              <line key={e.key} x1={e.x} x2={e.x} y1={e.y - 7} y2={e.y + 7} className="stroke-ink-3" strokeWidth={2.5} strokeLinecap="round">
                <title>{`${e.scope} was not passed on`}</title>
              </line>
            ),
          )}

          {/* Scopes added at a hop (by a token exchange) */}
          {m.origins.map((o) => (
            <g key={o.key}>
              <title>{`${o.scope} was added at this hop`}</title>
              <circle cx={o.x} cy={o.y} r={4.5} className="fill-lane" />
              <text x={o.x} y={o.y - 10} textAnchor="middle" className="fill-ink-3 text-[10.5px]">
                added
              </text>
            </g>
          ))}

          {m.stations.map((s) => (
            <Station key={s.key} station={s} />
          ))}

          {m.columns.map((c) => (
            <ColumnHead key={c.key} column={c} running={running} />
          ))}

          {m.cells.map((c) => (
            <ToolCell key={c.key} cell={c} running={running} />
          ))}

          {/* Hops last, so the whole band between two agents is one target. */}
          {m.hops.map((h) => (
            <HopBand key={h.hopId} hop={h} top={m.laneTop - 26} bottom={m.laneBottom} />
          ))}
        </svg>
      </div>
      <figcaption className="mt-3 border-t border-rule-2 pt-3">
        <Legend bypass={m.bypasses.length > 0} />
      </figcaption>
    </figure>
  );
}

function Station({ station: s }: { station: MapStation }) {
  const title =
    s.kind === "grant"
      ? `The user granted ${s.scope}`
      : s.kind === "used"
        ? `${s.agent} used ${s.scope}; a tool record confirms it`
        : s.kind === "excess"
          ? `${s.agent} held ${s.scope} and never used it`
          : `${s.agent} held ${s.scope}`;
  return (
    <g>
      <title>{title}</title>
      {s.kind === "grant" ? (
        <rect x={s.x - 5.5} y={s.y - 5.5} width={11} height={11} rx={2.5} className="fill-paper stroke-lane" strokeWidth={2.2} />
      ) : s.kind === "used" ? (
        <circle cx={s.x} cy={s.y} r={7} className="fill-lane" />
      ) : s.kind === "excess" ? (
        <circle cx={s.x} cy={s.y} r={7} className="fill-paper stroke-warn" strokeWidth={2.4} strokeDasharray="3.2 2.4" />
      ) : (
        <circle cx={s.x} cy={s.y} r={5.5} className="fill-paper stroke-lane" strokeWidth={2.4} />
      )}
    </g>
  );
}

function ColumnHead({ column: c, running }: { column: MapColumn; running: boolean }) {
  if (c.kind === "principal") {
    return (
      <g>
        <text x={c.x} y={20} textAnchor="middle" className="fill-ink-3 text-[11.5px]">
          on behalf of
        </text>
        <text x={c.x} y={40} textAnchor="middle" className="fill-ink text-[13.5px] font-bold">
          {c.name}
        </text>
        {c.sub && (
          <text x={c.x} y={58} textAnchor="middle" className="fill-ink-3 font-mono text-[11px]">
            {c.sub}
          </text>
        )}
      </g>
    );
  }
  const label = c.claim ? CLAIM_LABEL[c.claim] : "no claim";
  const pending = running && c.claim === "running";
  // No verdict reads as final before the run settles (domain-model §4); the steps table carries the provisional one.
  const verdict = running ? null : c.verdict;
  const w = 22 + label.length * 6.6;
  const kinds = c.credentialKinds;
  const risky = kinds.some((k) => k === "forwarded" || k === "shared");
  return (
    <g>
      <text x={c.x} y={20} textAnchor="middle" className="fill-ink text-[13.5px] font-bold">
        {c.name}
      </text>
      {/* The claim: hollow, outlined in the colour of what the records say. */}
      <rect
        x={c.x - w / 2}
        y={30}
        width={w}
        height={20}
        rx={6}
        strokeWidth={1.75}
        strokeDasharray={verdict === "unverified" ? "4 3" : undefined}
        className={cx(
          verdict === "indeterminate" ? "fill-[url(#am-hatch)]" : "fill-paper",
          verdict ? VERDICT_STROKE[verdict] : pending ? "stroke-live" : "stroke-ink-3",
        )}
      >
        <title>What the agent said. It is not evidence by itself.</title>
      </rect>
      <text x={c.x} y={40.5} textAnchor="middle" dominantBaseline="central" className="fill-ink-2 text-[12px] font-semibold">
        {label}
      </text>
      <text x={c.x} y={66} textAnchor="middle" className={cx("text-[11.5px] font-bold", verdict ? VERDICT_TEXT[verdict] : "fill-live")}>
        {pending ? "pending" : verdict ? VERDICT_WORDS[verdict] : ""}
      </text>
      {kinds.length > 0 && (
        <text x={c.x} y={84} textAnchor="middle" className={cx("text-[11.5px]", risky ? "fill-flag font-semibold" : "fill-ink-3")}>
          {`uses ${kinds.join(" and ")}`}
        </text>
      )}
    </g>
  );
}

function ToolCell({ cell: c, running }: { cell: MapCell; running: boolean }) {
  const parts = [OUTCOME_LABEL[c.outcome]];
  if (c.duplicate) parts.push("ran twice");
  if (!c.adjacent) parts.push(`by ${c.caller}`);
  const ix = c.x + TOOL_ICON_DX;
  const others = c.more > 0 ? ` ${c.more} more ${c.more === 1 ? "step" : "steps"} on this scope; this is the worst.` : "";
  return (
    <DrawerLink
      kind="step"
      id={c.stepId}
      className="group outline-none"
      // Starts with the visible words (WCAG 2.5.3 label in name), then what the eye gets from position and colour.
      label={`${c.operation}${c.more > 0 ? ` +${c.more} more` : ""}, ${parts.join(", ")}. On ${c.resource ?? "no resource"}${c.adjacent ? ` by ${c.caller}` : ""}, verdict ${VERDICT_LABEL[c.verdict].toLowerCase()}${running ? ", provisional while the run is running" : ""}.${others} Open the verification.`}
    >
      <rect
        x={c.x + 8}
        y={c.y - 16}
        width={TOOL_W - 16}
        height={32}
        rx={8}
        strokeWidth={2}
        className="fill-transparent stroke-transparent group-hover:fill-paper group-focus-visible:fill-paper group-focus-visible:stroke-link"
      />
      <OutcomeDot x={ix} y={c.y} outcome={c.outcome} />
      <text x={c.x + TOOL_TEXT_DX} y={c.y - 6} dominantBaseline="central" className="fill-ink font-mono text-[12px] group-hover:underline">
        {c.operation}
        {c.more > 0 ? ` +${c.more} more` : ""}
        {/* Not drawn; keeps the two lines apart as words in the link's text (label in name). */}
        {" "}
      </text>
      <text x={c.x + TOOL_TEXT_DX} y={c.y + 9} dominantBaseline="central" className={cx("text-[11.5px] font-bold", OUTCOME_TEXT[c.outcome])}>
        {parts.join(", ")}
      </text>
    </DrawerLink>
  );
}

function OutcomeDot({ x, y, outcome }: { x: number; y: number; outcome: StepOutcome }) {
  if (outcome === "unknown") {
    return (
      <g>
        <circle cx={x} cy={y} r={9} className="fill-[url(#am-hatch)] stroke-unk" strokeWidth={1.5} strokeDasharray="3 2" />
        <text x={x} y={y + 0.5} textAnchor="middle" dominantBaseline="central" className="fill-unk text-[11px] font-bold">
          ?
        </text>
      </g>
    );
  }
  const ok = outcome === "succeeded";
  return (
    <g>
      <circle cx={x} cy={y} r={9} className={ok ? "fill-ok" : "fill-bad"} />
      <path
        d={ok ? `M${x - 4} ${y} l2.8 2.8 5.2 -5.6` : `M${x - 3.5} ${y - 3.5} l7 7 M${x + 3.5} ${y - 3.5} l-7 7`}
        className="stroke-paper"
        strokeWidth={2.2}
        strokeLinecap="round"
        strokeLinejoin="round"
        fill="none"
      />
    </g>
  );
}

function HopBand({ hop: h, top, bottom }: { hop: MapHop; top: number; bottom: number }) {
  const cx0 = (h.x1 + h.x2) / 2;
  const pillW = Math.min(h.x2 - h.x1 - 8, 132);
  const diff = h.broken
    ? "chain broken"
    : [h.removed.length && `${h.removed.length} removed`, h.added.length && `${h.added.length} added`].filter(Boolean).join(", ") ||
      "no change";
  // Read after the visible words (WCAG 2.5.3 label in name), which already say the kind and the counts.
  const label = [
    `Hop from ${h.from} to ${h.to}, ${h.kind} credential`,
    h.removed.length ? `removed ${h.removed.join(", ")}` : "",
    h.added.length ? `added ${h.added.join(", ")}` : "",
    h.neededRemoved.length ? `${h.neededRemoved.join(", ")} was still needed downstream` : "",
    h.broken ? "the chain is broken here" : "",
  ]
    .filter(Boolean)
    .join("; ");
  return (
    <DrawerLink kind="hop" id={h.hopId} className="group outline-none" label={`${h.kind}, ${diff}. ${label}. Open the hop.`}>
      <rect
        x={h.x1}
        y={top}
        width={h.x2 - h.x1}
        height={bottom - top + 82}
        rx={12}
        strokeWidth={2}
        className="fill-transparent stroke-transparent group-hover:fill-link/5 group-focus-visible:fill-link/5 group-focus-visible:stroke-link"
      />
      <rect
        x={cx0 - pillW / 2}
        y={bottom + 26}
        width={pillW}
        height={38}
        rx={9}
        strokeWidth={h.tone ? 2 : 1.25}
        className={cx(
          "fill-paper group-hover:stroke-link",
          h.tone === "bad" ? "stroke-bad" : h.tone === "flag" ? "stroke-flag" : "stroke-rule",
        )}
      />
      <text
        x={cx0}
        y={bottom + 39}
        textAnchor="middle"
        dominantBaseline="central"
        className={cx(
          "text-[12px] font-bold",
          h.kind === "forwarded" || h.kind === "shared" ? "fill-flag" : h.tone === "bad" ? "fill-bad" : "fill-ink",
        )}
      >
        {h.kind}
        {" "}
      </text>
      <text x={cx0} y={bottom + 53} textAnchor="middle" dominantBaseline="central" className="fill-ink-2 text-[11px]">
        {diff}
      </text>
    </DrawerLink>
  );
}

function LegendItem({ mark, children }: { mark: ReactNode; children: ReactNode }) {
  return (
    <li className="flex items-center gap-1.5">
      <svg width="34" height="16" viewBox="0 0 34 16" aria-hidden focusable="false">
        {mark}
      </svg>
      {children}
    </li>
  );
}

function Legend({ bypass }: { bypass: boolean }) {
  return (
    <ul className="flex flex-wrap gap-x-5 gap-y-2 text-[12.5px] text-ink-2">
      <LegendItem
        mark={
          <>
            <line x1="2" x2="32" y1="8" y2="8" className="stroke-lane" strokeWidth="3" />
            <circle cx="17" cy="8" r="4.5" className="fill-paper stroke-lane" strokeWidth="2.2" />
          </>
        }
      >
        held
      </LegendItem>
      <LegendItem
        mark={
          <>
            <line x1="2" x2="32" y1="8" y2="8" className="stroke-lane" strokeWidth="3" />
            <circle cx="17" cy="8" r="6" className="fill-lane" />
          </>
        }
      >
        used, a tool record confirms it
      </LegendItem>
      <LegendItem
        mark={
          <>
            <line x1="2" x2="32" y1="8" y2="8" className="stroke-lane" strokeWidth="3" />
            <circle cx="17" cy="8" r="6" className="fill-paper stroke-warn" strokeWidth="2.2" strokeDasharray="3 2.2" />
          </>
        }
      >
        held, never used
      </LegendItem>
      <LegendItem
        mark={
          <>
            <line x1="4" x2="20" y1="8" y2="8" className="stroke-lane" strokeWidth="3" />
            <line x1="21" x2="21" y1="2" y2="14" className="stroke-ink-3" strokeWidth="2.4" strokeLinecap="round" />
          </>
        }
      >
        not passed on
      </LegendItem>
      <LegendItem
        mark={
          <>
            <line x1="2" x2="14" y1="8" y2="8" className="stroke-lane" strokeWidth="3" />
            <g className="stroke-bad" strokeWidth="2.4" strokeLinecap="round">
              <line x1="15" y1="15" x2="19" y2="1" />
              <line x1="21" y1="15" x2="25" y2="1" />
            </g>
          </>
        }
      >
        removed, still needed later
      </LegendItem>
      <LegendItem
        mark={
          <>
            <line x1="2" x2="32" y1="8" y2="8" className="stroke-flag" strokeWidth="3" />
          </>
        }
      >
        forwarded credential
      </LegendItem>
      {bypass && (
        <LegendItem
          mark={
            <path d="M 3 4 V 12 H 24 L 31 5" fill="none" className="stroke-lane" strokeWidth="3" strokeLinejoin="round" strokeLinecap="round" />
          }
        >
          an earlier agent called the tool itself
        </LegendItem>
      )}
      <LegendItem mark={<rect x="10" y="1" width="14" height="14" rx="3" className="fill-exhibit stroke-exhibit-rule" />}>
        tool record (evidence)
      </LegendItem>
      <LegendItem mark={<rect x="2" y="2" width="30" height="12" rx="4" className="fill-paper stroke-ink-3" strokeWidth="1.5" />}>
        agent claim (hearsay)
      </LegendItem>
    </ul>
  );
}
