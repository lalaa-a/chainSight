/**
 * Status vocabulary. Every mark is colour + icon or shape + text (ui-spec
 * section 9). Claims are hearsay and drawn hollow; verdicts rest on tool
 * records and are drawn solid.
 */
import type { ReactNode } from "react";
import type {
  ClaimStatus,
  CredentialKind,
  RunStatus,
  Severity,
  StepOutcome,
  Verdict,
} from "@/lib/api/types";
import { cx } from "@/lib/cx";
import {
  CLAIM_LABEL,
  CREDENTIAL_MEANING,
  OUTCOME_LABEL,
  RUN_STATUS_LABEL,
  SEVERITY_LABEL,
  VERDICT_LABEL,
} from "@/lib/labels";
import {
  IconAlert,
  IconCheck,
  IconFlag,
  IconForward,
  IconHelp,
  IconKey,
  IconLock,
  IconSwap,
  IconUsers,
  IconX,
} from "./icons";

const chip = "inline-flex items-center gap-1 whitespace-nowrap rounded-[5px] px-1.5 text-[12px] font-semibold leading-5";

export function LiveDot({ className }: { className?: string }) {
  return <span aria-hidden className={cx("live-dot inline-block size-2 rounded-full bg-live", className)} />;
}

const RUN_STYLE: Record<RunStatus, { cls: string; icon: ReactNode }> = {
  failed: { cls: "bg-bad-bg text-bad", icon: <IconX size={13} strokeWidth={2.2} /> },
  unverified: { cls: "border border-dashed border-warn text-warn", icon: <IconAlert size={13} strokeWidth={2} /> },
  flagged: { cls: "bg-flag-bg text-flag", icon: <IconFlag size={13} strokeWidth={2} /> },
  running: { cls: "bg-live-bg text-live", icon: <LiveDot /> },
  verified: { cls: "bg-ok-bg text-ok", icon: <IconCheck size={13} strokeWidth={2.2} /> },
};

export function RunStatusBadge({ status, provisional = false }: { status: RunStatus; provisional?: boolean }) {
  const s = RUN_STYLE[status];
  return (
    <span className={cx(chip, "py-px", s.cls, provisional && "outline-1 outline-offset-1 outline-current outline-dotted")}>
      {s.icon}
      {RUN_STATUS_LABEL[status]}
      {provisional && <span className="font-normal">, provisional</span>}
    </span>
  );
}

const VERDICT_STYLE: Record<Verdict, { cls: string; icon: ReactNode }> = {
  verified: { cls: "bg-ok text-paper", icon: <IconCheck size={13} strokeWidth={2.4} /> },
  contradicted: { cls: "bg-bad text-paper", icon: <IconX size={13} strokeWidth={2.4} /> },
  unverified: { cls: "border border-dashed border-warn text-warn", icon: <IconAlert size={13} strokeWidth={2} /> },
  indeterminate: { cls: "hatch border border-unk/50 text-unk", icon: <IconHelp size={13} strokeWidth={2} /> },
};

/** Verdict from the tool record. `pending` while the run is still running. */
export function VerdictBadge({
  verdict,
  pending = false,
  provisional = false,
  gap = false,
}: {
  verdict: Verdict;
  pending?: boolean;
  provisional?: boolean;
  gap?: boolean;
}) {
  if (pending) {
    return (
      <span className={cx(chip, "bg-live-bg py-px text-live")}>
        <LiveDot />
        Pending
      </span>
    );
  }
  const s = VERDICT_STYLE[verdict];
  return (
    <span className="inline-flex flex-wrap items-center gap-1">
      <span className={cx(chip, "py-px", s.cls)}>
        {s.icon}
        {VERDICT_LABEL[verdict]}
        {provisional && <span className="font-normal">, provisional</span>}
      </span>
      {gap && verdict === "unverified" && <span className="text-[12px] text-ink-3">possible telemetry gap</span>}
    </span>
  );
}

const CLAIM_RING: Record<Verdict, string> = {
  verified: "border-ok",
  contradicted: "border-bad",
  unverified: "border-warn border-dashed",
  indeterminate: "border-unk hatch",
};
const CLAIM_GLYPH: Record<Verdict, ReactNode> = {
  verified: <IconCheck size={12} strokeWidth={2.4} className="text-ok" />,
  contradicted: <IconX size={12} strokeWidth={2.4} className="text-bad" />,
  unverified: <IconAlert size={12} strokeWidth={2} className="text-warn" />,
  indeterminate: <IconHelp size={12} strokeWidth={2} className="text-unk" />,
};

/** What an agent said. Hollow on purpose: a claim is not evidence. */
export function ClaimBadge({
  claim,
  verdict,
  agent,
  pending = false,
}: {
  claim: ClaimStatus | null;
  verdict?: Verdict | null;
  agent?: string;
  pending?: boolean;
}) {
  if (!claim) return <span className="text-[12px] text-ink-3">no claim</span>;
  const v = pending ? null : (verdict ?? null);
  const said = `${agent ? `${agent} ` : ""}${CLAIM_LABEL[claim]}`;
  return (
    <span
      className={cx(
        chip,
        "border-[1.5px] bg-transparent font-medium text-ink-2",
        v ? CLAIM_RING[v] : pending ? "border-live" : "border-ink-3",
      )}
      title="What the agent said. It is not evidence by itself."
    >
      {v && CLAIM_GLYPH[v]}
      <span aria-hidden>{CLAIM_LABEL[claim]}</span>
      <span className="sr-only">
        Claim, not evidence: {said}
        {v ? `, ${VERDICT_LABEL[v].toLowerCase()} by the tool record` : pending ? ", pending" : ""}
      </span>
    </span>
  );
}

const OUTCOME_STYLE: Record<StepOutcome, { cls: string; icon: ReactNode }> = {
  succeeded: { cls: "text-ok", icon: <IconCheck size={13} strokeWidth={2.2} /> },
  denied: { cls: "text-bad", icon: <IconX size={13} strokeWidth={2.2} /> },
  failed: { cls: "text-bad", icon: <IconAlert size={13} strokeWidth={2} /> },
  unknown: { cls: "text-unk", icon: <IconHelp size={13} strokeWidth={2} /> },
};

/** What the tool recorded (solid fact) or that nothing was recorded. */
export function OutcomeMark({ outcome }: { outcome: StepOutcome }) {
  const s = OUTCOME_STYLE[outcome];
  return (
    <span className={cx(chip, "bg-exhibit px-1.5", s.cls)}>
      {s.icon}
      {OUTCOME_LABEL[outcome]}
    </span>
  );
}

const SEVERITY_STYLE: Record<Severity, { cls: string; bars: number }> = {
  high: { cls: "bg-bad-bg text-bad", bars: 3 },
  medium: { cls: "bg-warn-bg text-warn", bars: 2 },
  low: { cls: "bg-unk-bg text-unk", bars: 1 },
};

export function SeverityBadge({ severity }: { severity: Severity }) {
  const s = SEVERITY_STYLE[severity];
  return (
    <span className={cx(chip, "py-px", s.cls)}>
      <svg width="12" height="12" viewBox="0 0 12 12" aria-hidden focusable="false">
        {[0, 1, 2].map((i) => (
          <rect
            key={i}
            x={1 + i * 4}
            y={8 - i * 3}
            width="2.6"
            height={3 + i * 3}
            rx="0.8"
            fill="currentColor"
            opacity={i < s.bars ? 1 : 0.25}
          />
        ))}
      </svg>
      {SEVERITY_LABEL[severity]}
    </span>
  );
}

const CRED_STYLE: Record<CredentialKind, { cls: string; icon: ReactNode }> = {
  own: { cls: "border border-rule bg-paper-2 text-ink-2", icon: <IconKey size={13} /> },
  exchanged: { cls: "border border-rule bg-paper-2 text-ink-2", icon: <IconSwap size={13} /> },
  forwarded: { cls: "bg-flag-bg text-flag", icon: <IconForward size={13} strokeWidth={2} /> },
  shared: { cls: "bg-flag-bg text-flag", icon: <IconUsers size={13} /> },
  unknown: { cls: "bg-unk-bg text-unk", icon: <IconHelp size={13} /> },
};

export function CredentialKindBadge({ kind }: { kind: CredentialKind }) {
  const s = CRED_STYLE[kind];
  return (
    <span className={cx(chip, "py-px", s.cls)} title={CREDENTIAL_MEANING[kind]}>
      {s.icon}
      {kind}
    </span>
  );
}

export type ScopeState = "plain" | "removed" | "added" | "needed-removed" | "missing";

const SCOPE_STATE: Record<ScopeState, { cls: string; glyph: string; sr: string }> = {
  plain: { cls: "border-rule text-ink", glyph: "", sr: "" },
  removed: { cls: "border-rule text-ink-3", glyph: "−", sr: "removed " },
  added: { cls: "border-lane/40 text-lane", glyph: "+", sr: "added " },
  "needed-removed": { cls: "border-bad/50 bg-bad-bg text-bad", glyph: "−", sr: "removed but still needed " },
  missing: { cls: "border-bad/50 bg-bad-bg text-bad", glyph: "", sr: "missing " },
};

export function ScopeChip({
  scope,
  state = "plain",
  sensitive = false,
}: {
  scope: string;
  state?: ScopeState;
  sensitive?: boolean;
}) {
  const s = SCOPE_STATE[state];
  return (
    <span
      className={cx(
        "inline-flex items-center gap-0.5 whitespace-nowrap rounded-[5px] border px-1.5 font-mono text-[12px] leading-5",
        s.cls,
      )}
    >
      {s.sr && <span className="sr-only">{s.sr}</span>}
      {s.glyph && <span aria-hidden>{s.glyph}</span>}
      {scope}
      {sensitive && (
        <>
          <span title="Sensitive scope" className="ml-0.5 inline-flex">
            <IconLock size={11} className="text-ink-3" />
          </span>
          <span className="sr-only"> (sensitive scope)</span>
        </>
      )}
    </span>
  );
}

export function ScopeList({
  scopes,
  state,
  sensitive = [],
  empty = "none",
}: {
  scopes: string[];
  state?: (scope: string) => ScopeState;
  sensitive?: string[];
  empty?: string;
}) {
  if (!scopes.length) return <span className="text-[12.5px] text-ink-3">{empty}</span>;
  return (
    <span className="inline-flex flex-wrap gap-1">
      {scopes.map((s) => (
        <ScopeChip key={s} scope={s} state={state?.(s) ?? "plain"} sensitive={sensitive.includes(s)} />
      ))}
    </span>
  );
}

export function Mono({ children, className }: { children: ReactNode; className?: string }) {
  return <span className={cx("font-mono text-[12.5px]", className)}>{children}</span>;
}

export function Time({ iso, children }: { iso: string; children: ReactNode }) {
  return (
    <time dateTime={iso} title={iso}>
      {children}
    </time>
  );
}
