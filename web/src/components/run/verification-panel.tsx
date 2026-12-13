import type { Finding, Invocation, StepDetail } from "@/lib/api/types";
import { cx } from "@/lib/cx";
import { dateTime, shortId } from "@/lib/format";
import { CLAIM_LABEL, EFFECT_LABEL } from "@/lib/labels";
import { CopyButton } from "../copy-button";
import { ClaimBadge, CredentialKindBadge, ScopeList, VerdictBadge } from "../marks";
import { FindingList } from "./findings";
import { DrawerSection, DrawerTitle, FactRow, Facts, NotFoundInDrawer } from "./hop-panel";

function versions(inv: Invocation): string {
  const { version_before: b, version_after: a } = inv.effect;
  if (b === null || a === null) return "not reported";
  return b === a ? `v${a}, unchanged` : `v${b} → v${a}`;
}

const RESULT_TEXT = { response: "got a response", timeout: "timed out", error: "raised an error" } as const;

export function VerificationPanel({
  step,
  findings,
  gap,
  running,
  provisional,
}: {
  step: StepDetail | null;
  findings: Finding[];
  gap: boolean;
  running: boolean;
  provisional: boolean;
}) {
  if (!step) return <NotFoundInDrawer what="step" />;
  const claim =
    step.claims.filter((c) => c.subject === "step").sort((a, b) => b.reported_at.localeCompare(a.reported_at))[0] ?? null;
  const last = step.invocations.at(-1) ?? null;
  const stepFindings = findings.filter((f) => step.finding_ids.includes(f.finding_id));
  const attempts = [...new Set([...step.agent_attempts.map((a) => a.attempt), ...step.invocations.map((i) => i.attempt)])].sort(
    (a, b) => a - b,
  );
  const noRecord = gap ? "No tool record (possible telemetry gap)" : "No tool record";

  return (
    <div className="pb-6">
      <div className="px-6 pb-4 pt-5">
        <DrawerTitle sub={<>by {step.agent} on {step.tool}</>}>
          <span className="font-mono">{step.operation}</span>{" "}
          {step.resource_ref && <span className="font-mono text-[16px] font-semibold text-ink-2">{step.resource_ref}</span>}
        </DrawerTitle>
        <div className="mt-4 flex flex-wrap items-center justify-between gap-3 rounded-xl border border-rule bg-paper-2 px-4 py-3">
          <p className="text-[15px] font-semibold text-ink">{step.explanation}</p>
          <VerdictBadge verdict={step.verdict} pending={running && step.outcome === "unknown"} provisional={provisional || running} gap={gap} />
        </div>
      </div>

      <div className="grid gap-3 px-6 pb-5 md:grid-cols-3">
        {/* Hearsay: hollow, dashed */}
        <article className="rounded-xl border-[1.5px] border-dashed border-ink-3 p-3.5" aria-labelledby="col-claim">
          <h3 id="col-claim" className="text-[13.5px] font-bold text-ink">
            Agent claim
          </h3>
          <p className="mb-2.5 text-[12px] text-ink-3">What {step.agent} said</p>
          {claim ? (
            <Facts>
              <FactRow label="Status">
                <ClaimBadge claim={claim.status} verdict={running ? null : step.verdict} pending={running && claim.status === "running"} />
              </FactRow>
              <FactRow label="At">
                <time dateTime={claim.reported_at}>{dateTime(claim.reported_at, true)}</time>
              </FactRow>
              <FactRow label="Claimed">
                {claim.claimed_effects.length ? (
                  <ul className="space-y-0.5 font-mono text-[12px]">
                    {claim.claimed_effects.map((e, i) => (
                      <li key={i}>
                        {e.operation} {e.resource_ref}
                      </li>
                    ))}
                  </ul>
                ) : (
                  <span className="text-ink-3">nothing listed</span>
                )}
              </FactRow>
              {claim.reason_code && <FactRow label="Reason">{claim.reason_code}</FactRow>}
            </Facts>
          ) : (
            <p className="text-[13px] text-ink-3">The agent made no claim about this step.</p>
          )}
        </article>

        <article className="rounded-xl border border-rule bg-paper p-3.5" aria-labelledby="col-evidence">
          <h3 id="col-evidence" className="text-[13.5px] font-bold text-ink">
            Evidence
          </h3>
          <p className="mb-2.5 text-[12px] text-ink-3">The record, as the tool reported it</p>
          {last ? (
            <Facts>
              <FactRow label="Resource">
                <span className="font-mono text-[12.5px]">{last.effect.resource_ref ?? "none"}</span>
              </FactRow>
              <FactRow label="Version">
                <span className="font-mono text-[12.5px]">
                  {step.version_before !== null && step.version_after !== null
                    ? step.version_before === step.version_after
                      ? `v${step.version_after}, unchanged`
                      : `v${step.version_before} → v${step.version_after}`
                    : "not reported"}
                </span>
              </FactRow>
              <FactRow label="Change">{EFFECT_LABEL[step.effect]}</FactRow>
              <FactRow label="Digest">
                {last.effect.digest_after ? (
                  <span className="font-mono text-[12px]" title={last.effect.digest_after}>
                    {shortId(last.effect.digest_after, 19)}…
                  </span>
                ) : (
                  "none"
                )}
              </FactRow>
            </Facts>
          ) : (
            <p className="text-[13px] font-semibold text-unk">{noRecord}</p>
          )}
        </article>

        {/* Exhibit: solid */}
        <article className="rounded-xl border border-exhibit-rule bg-exhibit p-3.5" aria-labelledby="col-tool">
          <h3 id="col-tool" className="text-[13.5px] font-bold text-ink">
            Tool verification
          </h3>
          <p className="mb-2.5 text-[12px] text-ink-2">What {step.tool} decided</p>
          {last ? (
            <Facts>
              <FactRow label="Decision">
                <span className={cx("font-bold", last.decision.result === "allowed" ? "text-ok" : "text-bad")}>{last.decision.result}</span>
                {last.decision.reason_code && <span className="ml-1 text-ink-2">({last.decision.reason_code})</span>}
              </FactRow>
              <FactRow label="Required">
                <ScopeList scopes={last.decision.required_scopes} />
              </FactRow>
              <FactRow label="Missing">
                <ScopeList scopes={last.decision.missing_scopes} state={() => "missing"} />
              </FactRow>
              <FactRow label="Credential">
                <span className="flex flex-wrap items-center gap-1.5">
                  <span className="font-mono text-[12px]" title={last.credential.fp}>
                    {shortId(last.credential.fp, 11)}…
                  </span>
                  <CopyButton
                    value={last.credential.fp}
                    srLabel="credential fingerprint"
                    label="Copy"
                    copiedLabel="Copied"
                    className="px-1.5 py-0.5 text-[11.5px]"
                  />
                  <CredentialKindBadge kind={last.credential.kind} />
                </span>
              </FactRow>
              <FactRow label="Context">{last.context === "present" ? "present" : <span className="font-semibold text-bad">missing</span>}</FactRow>
            </Facts>
          ) : (
            <p className="text-[13px] font-semibold text-unk">{noRecord}</p>
          )}
        </article>
      </div>

      <DrawerSection title="Attempts">
        {attempts.length ? (
          <ol className="space-y-2">
            {attempts.map((n) => {
              const agentAttempt = step.agent_attempts.find((a) => a.attempt === n);
              const invs = step.invocations.filter((i) => i.attempt === n);
              return (
                <li key={n} className="grid gap-2 rounded-lg border border-rule-2 p-3 text-[13px] sm:grid-cols-[1fr_auto_1fr] sm:items-center">
                  <div>
                    <p className="font-semibold text-ink">Attempt {n}</p>
                    {agentAttempt ? (
                      <p className="text-ink-2">
                        {step.agent} {RESULT_TEXT[agentAttempt.result]}{" "}
                        <span className="text-ink-3">at {dateTime(agentAttempt.started_at, true)}</span>
                      </p>
                    ) : (
                      <p className="text-ink-3">Not reported by the agent</p>
                    )}
                  </div>
                  <span aria-hidden className="hidden text-ink-3 sm:block">
                    ⟷
                  </span>
                  <div className="rounded-md bg-exhibit px-2.5 py-1.5">
                    {invs.length ? (
                      invs.map((inv) => (
                        <p key={inv.invocation_id} className="text-ink">
                          <span className={cx("font-bold", inv.outcome === "succeeded" ? "text-ok" : "text-bad")}>{inv.outcome}</span>
                          <span className="font-mono text-[12px]">, {versions(inv)}</span>
                          {inv.idempotency.replayed && <span className="text-ink-2">, retry de-duplicated by the tool</span>}
                          <span className="block font-mono text-[11.5px] text-ink-2">invocation {shortId(inv.invocation_id, 13)}</span>
                        </p>
                      ))
                    ) : (
                      <p className="text-unk">No tool record for this attempt</p>
                    )}
                  </div>
                </li>
              );
            })}
          </ol>
        ) : (
          <p className="text-[13px] text-ink-3">No attempts were reported.</p>
        )}
        {step.duplicate_effect && (
          <p className="mt-3 text-[13px] font-semibold text-warn">Two distinct committed changes confirm a duplicate effect.</p>
        )}
        {claim && !last && (
          <p className="mt-3 text-[13px] text-ink-2">
            The agent {CLAIM_LABEL[claim.status]}, and no tool record exists to confirm or contradict it.
          </p>
        )}
      </DrawerSection>

      {stepFindings.length > 0 && (
        <DrawerSection title="Findings on this step">
          <FindingList findings={stepFindings} compact />
        </DrawerSection>
      )}
    </div>
  );
}
