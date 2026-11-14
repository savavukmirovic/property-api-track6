import type { UseQueryResult } from "@tanstack/react-query";
import { describe, expect, it } from "vitest";

import { ApiError } from "@/lib/api";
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

  it("does not invent as-of dates for empty panels", () => {
    const profile = {
      composedAt: "2026-11-14T12:00:00.000Z",
      panels: {
        sales: { asOf: null, unavailable: false, freshness: "fresh", lagLabel: null, escalated: false, sourceStatus: "ok", recordCount: 0 },
      },
      sales: [],
    } as unknown as ShapedPropertyProfile;
    const state = toPanelState(
      queryOf({ data: profile }),
      {
        thing: "sales",
        sourceLabel: "ACRIS",
        panel: "sales",
        pickData: (p) => p,
        isUnavailable: () => false,
        isEmpty: () => true,
      },
      () => undefined,
    );
    expect(state.status).toBe("empty");
    if (state.status === "empty") {
      expect(state.asOf).toBeNull();
      expect(state.message).not.toContain("2026-11-14");
    }
  });

  it("uses not-found copy for missing profiles", () => {
    const state = toPanelState(
      queryOf({ isError: true, error: new ApiError(404, "No property profile", "not_found") }),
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
    expect(state.status === "failed" && state.message).toContain("No property profile for this BBL");
  });
});