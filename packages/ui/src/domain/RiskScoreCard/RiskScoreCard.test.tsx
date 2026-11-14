import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { RiskScoreCard, RiskUnavailable } from "./RiskScoreCard";

const drivers = ["3 open ECB", "1 HPD class C", "permit expired 2024"] as const;

describe("RiskScoreCard", () => {
  it("web shows the score next to its drivers and provenance", () => {
    render(<RiskScoreCard score={62} drivers={drivers} asOf="2026-08-12" />);
    expect(screen.getByText("62")).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Risk drivers" })).toBeInTheDocument();
    expect(screen.getAllByRole("listitem")).toHaveLength(3);
    expect(screen.getByText(/Computed once, by the Property API · as of 12 Aug 2026/)).toBeInTheDocument();
  });

  it("mobile is a pill that expands to the drivers", async () => {
    render(<RiskScoreCard score={62} drivers={drivers} asOf="2026-08-12" density="mobile" />);
    const pill = screen.getByRole("button", { name: "Risk 62 · 3 drivers" });
    expect(screen.getByText("3 open ECB")).not.toBeVisible();
    await userEvent.click(pill);
    expect(pill).toHaveAttribute("aria-expanded", "true");
    expect(screen.getByText("3 open ECB")).toBeVisible();
  });
});

describe("RiskUnavailable", () => {
  it("says the score is unavailable and retries all", async () => {
    const onRetry = vi.fn();
    render(<RiskUnavailable onRetry={onRetry} />);
    expect(screen.getByRole("alert")).toHaveTextContent("Risk score unavailable");
    await userEvent.click(screen.getByRole("button", { name: "Retry all" }));
    expect(onRetry).toHaveBeenCalledOnce();
  });
});
