import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { SearchResults } from "./SearchResults";
import type { SearchState } from "./SearchResults";

const handlers = () => ({
  onSelect: vi.fn(),
  onSuggestBorough: vi.fn(),
  onBblSubmit: vi.fn(),
});

const renderResults = (state: SearchState, h = handlers()) => {
  render(<SearchResults state={state} listboxId="matches" selectedIndex={0} {...h} />);
  return h;
};

describe("SearchResults", () => {
  it("idle renders nothing", () => {
    const { container } = render(
      <SearchResults state={{ status: "idle" }} listboxId="m" selectedIndex={0} {...handlers()} />,
    );
    expect(container).toBeEmptyDOMElement();
  });

  it("loading shows three skeleton rows", () => {
    renderResults({ status: "loading" });
    expect(screen.getByRole("status", { name: "Loading matches" })).toBeInTheDocument();
  });

  it("results render a listbox of options", async () => {
    const h = renderResults({
      status: "results",
      matches: [
        { id: "a", label: "350 5th Ave", detail: "BBL 1008350035", confidence: 1, matchType: "exact" },
        { id: "b", label: "350 5th St", detail: "guessed", confidence: 0.4, matchType: "fallback" },
      ],
    });
    expect(screen.getByRole("listbox", { name: "Matches" })).toBeInTheDocument();
    expect(screen.getAllByRole("option")).toHaveLength(2);
    expect(screen.getByRole("option", { selected: true })).toHaveAttribute("id", "matches-a");
    await userEvent.click(screen.getByRole("option", { name: /350 5th St/ }));
    expect(h.onSelect).toHaveBeenCalledWith(expect.objectContaining({ id: "b" }));
  });

  it("empty offers boroughs and a labelled BBL box", async () => {
    const h = renderResults({ status: "empty", query: "350 fith" });
    expect(screen.getByText("No matches for “350 fith”")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Brooklyn" }));
    expect(h.onSuggestBorough).toHaveBeenCalledWith("Brooklyn");
    await userEvent.type(screen.getByLabelText("Or enter a BBL"), "1008350035{Enter}");
    expect(h.onBblSubmit).toHaveBeenCalledWith("1008350035");
  });

  it("failed is an alert, not 'no results', with a retry", async () => {
    const onRetry = vi.fn();
    renderResults({ status: "failed", onRetry });
    expect(screen.getByRole("alert")).toHaveTextContent("We couldn’t reach the address service.");
    expect(screen.queryByText(/No matches/)).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(onRetry).toHaveBeenCalledOnce();
  });
});
