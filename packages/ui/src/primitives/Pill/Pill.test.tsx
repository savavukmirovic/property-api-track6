import { render, screen } from "@testing-library/react";

import { Pill } from "./Pill";

describe("Pill", () => {
  it("status pills carry a decorative dot", () => {
    const { container } = render(
      <Pill family="status" tone="loaded">
        as of 12 Aug 2026
      </Pill>,
    );
    expect(screen.getByText("as of 12 Aug 2026")).toBeInTheDocument();
    expect(container.querySelector("[aria-hidden]")).not.toBeNull();
  });

  it("escalated stale drops the dot", () => {
    const { container } = render(
      <Pill family="status" tone="stale" escalated>
        as of Feb 2025 — lagging 21 mo
      </Pill>,
    );
    expect(container.querySelector("[aria-hidden]")).toBeNull();
  });

  it("match pills render their icon as decoration", () => {
    render(
      <Pill family="match" tone="fallback" icon={<svg data-testid="i" />}>
        Fallback
      </Pill>,
    );
    expect(screen.getByTestId("i").parentElement).toHaveAttribute("aria-hidden", "true");
  });
});
