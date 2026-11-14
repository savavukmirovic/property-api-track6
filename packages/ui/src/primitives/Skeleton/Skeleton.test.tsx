import { render, screen } from "@testing-library/react";

import { Skeleton } from "./Skeleton";

describe("Skeleton", () => {
  it("rows announce a busy, labelled region", () => {
    const { container } = render(<Skeleton label="Loading matches" rows={3} />);
    expect(screen.getByRole("status", { name: "Loading matches" })).toHaveAttribute("aria-busy", "true");
    expect(container.firstElementChild?.children).toHaveLength(3);
  });

  it("lines render two placeholder lines", () => {
    const { container } = render(<Skeleton label="Loading Zoning" variant="lines" />);
    expect(container.firstElementChild?.children).toHaveLength(2);
  });
});
