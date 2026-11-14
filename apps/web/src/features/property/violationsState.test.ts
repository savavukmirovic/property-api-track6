import { describe, expect, it } from "vitest";

import { violationsSourcesEmpty, violationsSourcesFailed } from "./violationsState";

describe("violations panel state", () => {
  it("treats any null violation source as failed", () => {
    expect(
      violationsSourcesFailed({
        dob: [],
        ecb: null,
        hpd: [],
      }),
    ).toBe(true);
  });

  it("is only empty when every source answered with no rows", () => {
    const violations = { dob: [], ecb: [], hpd: [] };
    expect(violationsSourcesFailed(violations)).toBe(false);
    expect(violationsSourcesEmpty(violations)).toBe(true);
  });

  it("is not empty when a source failed", () => {
    expect(
      violationsSourcesEmpty({
        dob: [],
        ecb: null,
        hpd: [],
      }),
    ).toBe(false);
  });
});