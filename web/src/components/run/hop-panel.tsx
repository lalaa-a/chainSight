import type { ReactNode } from "react";
import type { CredentialView, Finding, HopDetail } from "@/lib/api/types";
import { cx } from "@/lib/cx";
import { dateTime } from "@/lib/format";
import { CREDENTIAL_MEANING } from "@/lib/labels";
import { unique } from "@/lib/scopes";
import { CopyButton } from "../copy-button";
import { IconCheck } from "../icons";
import { CredentialKindBadge, ScopeList } from "../marks";
import { FindingList } from "./findings";

export function DrawerSection({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="border-t border-rule-2 px-6 py-5">
      <h3 className="mb-3 text-[14px] font-bold text-ink">{title}</h3>
      {children}
    </section>
  );
}

export function DrawerTitle({ children, sub }: { children: ReactNode; sub?: ReactNode }) {
  return (
    <div className="pr-12">
      <h2 id="drawer-title" data-drawer-title tabIndex={-1} className="text-[19px] font-bold leading-snug tracking-tight text-ink outline-none">
        {children}
      </h2>
      {sub && <p className="mt-0.5 text-[13px] text-ink-2">{sub}</p>}
    </div>
  );
}

export function Facts({ children }: { children: ReactNode }) {
  return <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-2 text-[13px]">{children}</dl>;
}

export function FactRow({ label, children }: { label: string; children: ReactNode }) {
  return (
    <>
      <dt className="text-ink-3">{label}</dt>
      <dd className="min-w-0 text-ink">{children}</dd>
    </>
  );
}

export function NotFoundInDrawer({ what }: { what: "hop" | "step" }) {
  return (
    <div className="px-6 py-6">
      <DrawerTitle>{what === "hop" ? "Hop not found" : "Step not found"}</DrawerTitle>
      <p className="mt-2 text-[13.5px] text-ink-2">
        This run has no {what} with that id. Close this panel to go back to the run.
      </p>
    </div>
  );
}

function Yes({ on }: { on: boolean }) {
  return on ? (
    <span className="inline-flex text-ink">
      <IconCheck size={14} strokeWidth={2.2} />
      <span className="sr-only">yes</span>
    </span>
  ) : (
    <span className="text-ink-3">
      <span aria-hidden>–</span>
      <span className="sr-only">no</span>
    </span>
  );
}

export function CredentialFacts({ cred, gapNote }: { cred: CredentialView | null; gapNote?: string }) {
  if (!cred) return <p className="text-[13px] text-ink-3">{gapNote ?? "Not reported"}</p>;
  return (
    <Facts>
      <FactRow label="Fingerprint">
        <span className="inline-flex flex-wrap items-center gap-2">
          <span className="break-all font-mono text-[12.5px]">{cred.fp}</span>
          <CopyButton value={cred.fp} srLabel="credential fingerprint" className="px-1.5 py-0.5" />
        </span>
      </FactRow>
      <FactRow label="Kind">
        <span className="flex flex-wrap items-center gap-2">
          <CredentialKindBadge kind={cred.kind} />
          <span className="text-ink-2">{CREDENTIAL_MEANING[cred.kind]}</span>
        </span>
      </FactRow>
      <FactRow label="Scopes">
        <ScopeList scopes={cred.scopes} />
        <span className="ml-1 text-[12px] text-ink-3">from {cred.scope_source === "jwt" ? "the token" : cred.scope_source}</span>
      </FactRow>
      <FactRow label="Audience">{cred.aud.length ? cred.aud.join(", ") : <span className="text-ink-3">none</span>}</FactRow>
      <FactRow label="Acting for">{cred.act_chain.length ? cred.act_chain.join(", then ") : <span className="text-ink-3">no act claim</span>}</FactRow>
      <FactRow label="Expires">
        {cred.expires_at ? (
          <time dateTime={cred.expires_at}>{dateTime(cred.expires_at, true)}</time>
        ) : (
          <span className="text-ink-3">not known</span>
        )}
      </FactRow>
    </Facts>
  );
}

export function HopPanel({ hop, findings, gap }: { hop: HopDetail | null; findings: Finding[]; gap: boolean }) {
  if (!hop) return <NotFoundInDrawer what="hop" />;
  const needed = new Set(hop.downstream.flatMap((d) => d.required_scopes));
  const scopes = unique([...hop.held_scopes, ...hop.requested_scopes, ...hop.delegated_scopes, ...hop.added_scopes, ...needed]);
  const broken = !hop.received_at || hop.context === "missing";
  const hopFindings = findings.filter((f) => hop.finding_ids.includes(f.finding_id));
  const fpMatches = hop.inbound_credential ? hop.inbound_credential.fp === hop.credential.fp : null;

  const status = (s: string): { text: string; cls: string } => {
    if (hop.added_scopes.includes(s)) return { text: "added", cls: "text-lane" };
    if (hop.removed_scopes.includes(s))
      return needed.has(s) ? { text: "removed, still needed", cls: "font-bold text-bad" } : { text: "removed", cls: "text-ink-3" };
    if (hop.held_scopes.includes(s) && hop.delegated_scopes.includes(s)) return { text: "kept", cls: "text-ink" };
    if (needed.has(s)) return { text: "needed, never held", cls: "font-bold text-bad" };
    return { text: "not held", cls: "text-ink-3" };
  };

  return (
    <div className="pb-6">
      <div className="px-6 pb-4 pt-5">
        <DrawerTitle
          sub={
            <>
              Sent <time dateTime={hop.sent_at}>{dateTime(hop.sent_at, true)}</time>
              {hop.received_at ? (
                <>, received {dateTime(hop.received_at, true)}</>
              ) : (
                <>, never received</>
              )}
            </>
          }
        >
          {hop.from_agent} <span aria-hidden className="text-ink-3">→</span>
          <span className="sr-only"> to </span> {hop.to_agent}
        </DrawerTitle>
        <div className="mt-3 flex flex-wrap gap-1.5">
          <CredentialKindBadge kind={hop.credential.kind} />
          {hop.authority_changed && (
            <span className="rounded-[5px] border border-rule px-1.5 text-[12px] font-semibold leading-5 text-ink-2">authority changed</span>
          )}
          {broken && <span className="rounded-[5px] bg-unk-bg px-1.5 text-[12px] font-semibold leading-5 text-unk">chain broken</span>}
        </div>
      </div>

      <DrawerSection title="Scopes">
        <div className="relative overflow-x-auto">
          <table className="w-full border-collapse text-[13px]">
            <thead>
              <tr className="border-b border-rule text-left text-[12px] text-ink-3">
                <th scope="col" className="py-1.5 pr-3 font-semibold">Scope</th>
                <th scope="col" className="px-2 py-1.5 font-semibold">Held</th>
                <th scope="col" className="px-2 py-1.5 font-semibold">Requested</th>
                <th scope="col" className="px-2 py-1.5 font-semibold">Passed on</th>
                <th scope="col" className="px-2 py-1.5 font-semibold">Needed later</th>
                <th scope="col" className="py-1.5 pl-2 font-semibold">Result</th>
              </tr>
            </thead>
            <tbody>
              {scopes.map((s) => {
                const st = status(s);
                return (
                  <tr key={s} className="border-b border-rule-2 last:border-b-0">
                    <th scope="row" className="py-1.5 pr-3 text-left font-mono text-[12.5px] font-normal">{s}</th>
                    <td className="px-2 py-1.5"><Yes on={hop.held_scopes.includes(s)} /></td>
                    <td className="px-2 py-1.5"><Yes on={hop.requested_scopes.includes(s)} /></td>
                    <td className="px-2 py-1.5"><Yes on={hop.delegated_scopes.includes(s)} /></td>
                    <td className="px-2 py-1.5"><Yes on={needed.has(s)} /></td>
                    <td className={cx("py-1.5 pl-2", st.cls)}>{st.text}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
        <ul className="mt-2 flex flex-wrap gap-x-4 gap-y-1 text-[12px] text-ink-3">
          <li>
            <span aria-hidden className="font-mono font-bold text-lane">+</span> added by a token exchange
          </li>
          <li>
            <span aria-hidden className="font-mono font-bold">−</span> removed
          </li>
          <li>
            <span aria-hidden className="font-mono font-bold text-bad">−</span> removed but still needed later
          </li>
        </ul>
      </DrawerSection>

      <DrawerSection title="Decision">
        {hop.exchange ? (
          <div className="space-y-2">
            <p className="text-[13px] text-ink-2">
              Token exchange ({hop.exchange.method === "rfc8693" ? "RFC 8693" : "custom"}) at{" "}
              <time dateTime={hop.exchange.at}>{dateTime(hop.exchange.at, true)}</time>
            </p>
            <Facts>
              <FactRow label="Requested">
                <ScopeList
                  scopes={hop.exchange.requested_scopes}
                  state={(s) => (hop.exchange!.granted_scopes.includes(s) ? "plain" : needed.has(s) ? "needed-removed" : "removed")}
                />
              </FactRow>
              <FactRow label="Granted">
                <ScopeList
                  scopes={hop.exchange.granted_scopes}
                  state={(s) => (hop.exchange!.requested_scopes.includes(s) ? "plain" : "added")}
                />
              </FactRow>
            </Facts>
          </div>
        ) : (
          <p className="text-[13px] text-ink-2">No token exchange was recorded at this hop.</p>
        )}
        <h4 className="mb-1.5 mt-4 text-[12.5px] font-semibold text-ink-3">What the tool decided downstream</h4>
        {hop.downstream.length ? (
          <ul className="space-y-1.5 text-[13px]">
            {hop.downstream.map((d) => (
              <li key={d.step_id} className="flex flex-wrap items-center gap-x-2 gap-y-1">
                <span className="font-mono text-[12.5px]">
                  {d.tool} {d.operation}
                </span>
                {d.decision === "allowed" ? (
                  <span className="font-semibold text-ok">allowed</span>
                ) : d.decision === "denied" ? (
                  <span className="font-semibold text-bad">denied</span>
                ) : (
                  <span className="text-unk">no tool record{gap ? " (possible telemetry gap)" : ""}</span>
                )}
                {d.missing_scopes.length > 0 && (
                  <span className="text-ink-2">
                    missing <ScopeList scopes={d.missing_scopes} state={() => "missing"} />
                  </span>
                )}
              </li>
            ))}
          </ul>
        ) : (
          <p className="text-[13px] text-ink-3">No tool calls below this hop.</p>
        )}
      </DrawerSection>

      <DrawerSection title={`Credential sent by ${hop.from_agent}`}>
        <details>
          <summary className="cursor-pointer rounded text-[13px] font-semibold text-link hover:underline">
            Show credential details
          </summary>
          <div className="mt-3">
            <CredentialFacts cred={hop.credential} />
          </div>
        </details>
      </DrawerSection>

      <DrawerSection title={`Credential as ${hop.to_agent} saw it`}>
        {fpMatches !== null && (
          <p className={cx("mb-3 text-[13px] font-semibold", fpMatches ? "text-ink" : "text-ink-2")}>
            {fpMatches ? "Same fingerprint as the one sent" : "Different fingerprint from the one sent"}
          </p>
        )}
        <details>
          <summary className="cursor-pointer rounded text-[13px] font-semibold text-link hover:underline">
            Show credential details
          </summary>
          <div className="mt-3">
            <CredentialFacts
              cred={hop.inbound_credential}
              gapNote={broken ? "The callee never received the context." : gap ? "Not reported (possible telemetry gap)." : "Not reported."}
            />
          </div>
        </details>
      </DrawerSection>

      <DrawerSection title="A2A">
        <Facts>
          <FactRow label="Task id">
            {hop.a2a.task_id ? (
              <>
                <span className="font-mono text-[12.5px]">{hop.a2a.task_id}</span>
                <span className="ml-1.5 text-[12px] text-ink-3">assigned by the server</span>
              </>
            ) : (
              <span className="text-ink-3">not reported</span>
            )}
          </FactRow>
          <FactRow label="Context id">
            {hop.a2a.context_id ? <span className="font-mono text-[12.5px]">{hop.a2a.context_id}</span> : <span className="text-ink-3">not reported</span>}
          </FactRow>
          <FactRow label="Message id">
            {hop.a2a.message_id ? <span className="font-mono text-[12.5px]">{hop.a2a.message_id}</span> : <span className="text-ink-3">not reported</span>}
          </FactRow>
          <FactRow label="Trace context">{hop.context === "present" ? "present" : <span className="font-semibold text-bad">missing</span>}</FactRow>
          <FactRow label="Hop id">
            <span className="font-mono text-[12.5px]">{hop.hop_id}</span>
          </FactRow>
        </Facts>
      </DrawerSection>

      {hopFindings.length > 0 && (
        <DrawerSection title="Findings on this hop">
          <FindingList findings={hopFindings} compact />
        </DrawerSection>
      )}
    </div>
  );
}
