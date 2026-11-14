import { formatAsOf } from "./formatAsOf";

describe("formatAsOf", () => {
  it("formats a fresh date as D Mon YYYY", () => {
    expect(formatAsOf("2026-08-12")).toBe("12 Aug 2026");
  });

  it("formats a stale date as Mon YYYY", () => {
    expect(formatAsOf("2025-02-03", "month")).toBe("Feb 2025");
  });

  it("formats a mobile date as D Mon", () => {
    expect(formatAsOf("2026-08-12T23:30:00Z", "short")).toBe("12 Aug");
  });

  it("returns an unparseable value unchanged", () => {
    expect(formatAsOf("[DATE]")).toBe("[DATE]");
  });
});
