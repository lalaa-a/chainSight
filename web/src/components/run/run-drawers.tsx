"use client";

import { useSearchParams } from "next/navigation";
import type { Finding, HopDetail, StepDetail } from "@/lib/api/types";
import { Drawer } from "./drawer";
import { closeDrawer } from "./drawer-state";
import { HopPanel } from "./hop-panel";
import { VerificationPanel } from "./verification-panel";

/**
 * `?hop=` opens the hop drawer, `?step=` the verification drawer; `?step` wins
 * when both are present. The prototype has every detail loaded with the page;
 * live mode fetches getHop / getStep when a drawer opens.
 */
export function RunDrawers({
  hops,
  steps,
  findings,
  gap,
  running,
  provisional,
}: {
  hops: HopDetail[];
  steps: StepDetail[];
  findings: Finding[];
  gap: boolean;
  running: boolean;
  provisional: boolean;
}) {
  const params = useSearchParams();
  const stepId = params.get("step");
  const hopId = stepId ? null : params.get("hop");
  const contentKey = stepId ? `step:${stepId}` : hopId ? `hop:${hopId}` : null;

  return (
    <Drawer open={contentKey !== null} contentKey={contentKey} width={stepId ? 800 : 600} onClose={closeDrawer}>
      {stepId ? (
        <VerificationPanel
          step={steps.find((s) => s.step_id === stepId) ?? null}
          findings={findings}
          gap={gap}
          running={running}
          provisional={provisional}
        />
      ) : hopId ? (
        <HopPanel hop={hops.find((h) => h.hop_id === hopId) ?? null} findings={findings} gap={gap} />
      ) : null}
    </Drawer>
  );
}
