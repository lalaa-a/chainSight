"use client";

import { useCallback, useEffect, useState } from "react";
import type { ApiKey } from "@/lib/api/types";
import { day, time } from "@/lib/format";
import { RevokeKeyButton } from "./revoke-key-button";

const th = "px-3 py-2 text-left text-[12px] font-semibold text-ink-3";

export function KeysTable({ project, keys }: { project: string; keys: ApiKey[] }) {
  const [toast, setToast] = useState<string | null>(null);
  const onRevoked = useCallback((label: string) => setToast(`${label} was revoked.`), []);

  useEffect(() => {
    if (!toast) return;
    const timer = setTimeout(() => setToast(null), 5000);
    return () => clearTimeout(timer);
  }, [toast]);

  return (
    <>
      {toast && (
        <p role="status" aria-live="polite" className="fixed bottom-4 right-4 z-50 max-w-[min(24rem,calc(100vw-2rem))] rounded-lg border border-rule bg-paper px-4 py-3 text-sm text-ink shadow-lg">
          {toast}
        </p>
      )}
      <div className="relative overflow-x-auto rounded-xl border border-rule bg-paper">
        <table className="w-full min-w-[760px] border-collapse">
          <thead className="border-b border-rule">
            <tr>
              <th scope="col" className={th}>Label</th>
              <th scope="col" className={th}>Role</th>
              <th scope="col" className={th}>Bound to</th>
              <th scope="col" className={th}>Prefix</th>
              <th scope="col" className={th}>Created</th>
              <th scope="col" className={th}>Last used</th>
              <th scope="col" className={th}>Status</th>
              <th scope="col" className={th}>
                <span className="sr-only">Actions</span>
              </th>
            </tr>
          </thead>
          <tbody>
            {keys.map((key) => {
              const revoked = Boolean(key.revoked_at);
              return (
                <tr key={key.key_id} className={`border-b border-rule-2 text-[13px] last:border-b-0 ${revoked ? "text-ink-3" : "text-ink"}`}>
                  <td className="px-3 py-2.5 font-semibold">{key.label}</td>
                  <td className="px-3 py-2.5">{key.role}</td>
                  <td className="px-3 py-2.5">{key.bound_name ?? <span className="text-ink-3">any agent</span>}</td>
                  <td className="px-3 py-2.5 font-mono text-[12.5px]">{key.prefix}</td>
                  <td className="px-3 py-2.5">{day(key.created_at)}</td>
                  <td className="px-3 py-2.5">
                    {key.last_used_at ? `${day(key.last_used_at)}, ${time(key.last_used_at, false)} UTC` : "Never"}
                  </td>
                  <td className="px-3 py-2.5">
                    {revoked ? (
                      <span className="line-through decoration-ink-3">Revoked {day(key.revoked_at!)}</span>
                    ) : (
                      <span className="font-semibold text-ok">Active</span>
                    )}
                  </td>
                  <td className="px-3 py-2.5 text-right">
                    {!revoked && (
                      <RevokeKeyButton
                        project={project}
                        keyId={key.key_id}
                        label={key.label}
                        identifier={key.prefix}
                        onRevoked={onRevoked}
                      />
                    )}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </>
  );
}
