import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { PropertyHeader } from "./PropertyHeader";

describe("PropertyHeader", () => {
  it("renders address, identifiers, match quality and real actions", async () => {
    const onSave = vi.fn();
    render(
      <PropertyHeader
        address="350 5th Ave"
        borough="Manhattan"
        bbl="1008350035"
        bin="1015862"
        matchType="exact"
        backHref="/"
        reportHref="/properties/1008350035/report"
        onSave={onSave}
      />,
    );
    expect(screen.getByRole("heading", { level: 1, name: "350 5th Ave" })).toBeInTheDocument();
    expect(screen.getByText(/Manhattan · BBL 1008350035 · BIN 1015862/)).toBeInTheDocument();
    expect(screen.getByText("Exact match")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "← Back to search" })).toHaveAttribute("href", "/");
    expect(screen.getByRole("link", { name: "Printable report" })).toHaveAttribute(
      "href",
      "/properties/1008350035/report",
    );
    await userEvent.click(screen.getByRole("button", { name: "Save to watchlist" }));
    expect(onSave).toHaveBeenCalledOnce();
  });

  it("hides match quality when matchType is omitted", () => {
    render(
      <PropertyHeader
        address="BBL 1008350041"
        borough="New York City"
        bbl="1008350041"
        backHref="/"
        reportHref="/properties/1008350041/report"
        onSave={() => {}}
      />,
    );
    expect(screen.queryByText("Exact match")).not.toBeInTheDocument();
    expect(screen.queryByText("Fallback match")).not.toBeInTheDocument();
  });
});
