import type { UseQueryResult } from "@tanstack/react-query";
import { describe, expect, it } from "vitest";

import type { ShapedPropertyProfile } from "@/lib/bff";

import { toPanelState } from "./toPanelState";

function queryOf(
  overrides: Partial<UseQueryResult<ShapedPropertyProfile>> = {},
): UseQueryResult<ShapedPropertyProfile> {
  return {
    isPending: false,
    isError: false,
    data: undefined,
    ...overrides,
  } as UseQueryResult<ShapedPropertyProfile>;
}

describe("toPanelState", () => {
  it("returns loading when pending", () => {
    const state = toPanelState(
      queryOf({ isPending: true }),
      {
        thing: "sales",
        sourceLabel: "ACRIS",
        panel: "sales",
        pickData: (p) => p,
        isUnavailable: () => false,
        isEmpty: () => false,
      },
      () => undefined,
    );
    expect(state.status).toBe("loading");
  });

  it("returns failed when query errors", () => {
    const state = toPanelState(
      queryOf({ isError: true }),
      {
        thing: "sales",
        sourceLabel: "ACRIS",
        panel: "sales",
        pickData: (p) => p,
        isUnavailable: () => false,
        isEmpty: () => false,
      },
      () => undefined,
    );
    expect(state.status).toBe("failed");
  });
});