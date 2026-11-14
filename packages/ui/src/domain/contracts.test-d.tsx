import { expectTypeOf } from "vitest";

import { DataPanel } from "./DataPanel/DataPanel";
import type { PanelState } from "./DataPanel/types";
import { RiskScoreCard } from "./RiskScoreCard/RiskScoreCard";

describe("type contracts", () => {
  it("a failed panel cannot be built without a retry", () => {
    // @ts-expect-error onRetry is required on failed
    const failed: PanelState<string> = { status: "failed", message: "x" };
    expectTypeOf(failed).toEqualTypeOf<PanelState<string>>();
  });

  it("an empty panel needs a dated, positive message", () => {
    // @ts-expect-error message and asOf are required on empty
    const empty: PanelState<string> = { status: "empty" };
    expectTypeOf(empty).toEqualTypeOf<PanelState<string>>();
  });

  it("a fresh verdict cannot be passed as stale", () => {
    const stale: PanelState<string> = {
      status: "stale",
      data: "x",
      asOf: "2025-02-01",
      // @ts-expect-error fresh data is loaded, not stale
      verdict: "fresh",
      lagLabel: "",
    };
    expectTypeOf(stale).toEqualTypeOf<PanelState<string>>();
  });

  it("the risk score never renders without drivers", () => {
    // @ts-expect-error drivers must be non-empty
    expectTypeOf(<RiskScoreCard score={62} drivers={[]} asOf="2026-08-12" />).not.toBeAny();
  });

  it("DataPanel takes no className or style", () => {
    const panel = (
      <DataPanel
        title="t"
        source="s"
        state={{ status: "loading" }}
        renderData={() => null}
        // @ts-expect-error domain components have no style passthrough
        className="x"
      />
    );
    expectTypeOf(panel).not.toBeAny();
  });
});
