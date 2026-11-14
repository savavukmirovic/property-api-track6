import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { MatchRow } from "./MatchRow";

const base = {
  label: "350 5th Ave, Manhattan",
  detail: "BBL 1008350035 · BIN 1015862",
  confidence: 1,
  selected: false,
  onSelect: () => undefined,
};

describe("MatchRow", () => {
  it("exact shows an EXACT pill and two-decimal confidence", () => {
    render(<MatchRow {...base} matchType="exact" />);
    const row = screen.getByRole("option");
    expect(row).toHaveTextContent("Exact");
    expect(row).toHaveTextContent("confidence 1.00");
    expect(row).not.toHaveTextContent("Fallback");
  });

  it("fallback shows a FALLBACK pill", () => {
    render(
      <MatchRow
        {...base}
        matchType="fallback"
        confidence={0.42}
        detail="Fallback match — street matched, house number guessed."
      />,
    );
    const row = screen.getByRole("option");
    expect(row).toHaveTextContent("Fallback");
    expect(row).toHaveTextContent("confidence 0.42");
  });

  it("warns on condo billing lots", () => {
    render(<MatchRow {...base} matchType="exact" bbl="1008357501" />);
    expect(screen.getByRole("option")).toHaveTextContent(
      "condo billing lot — sale history may be incomplete",
    );
  });

  it("reports selection and calls onSelect", async () => {
    const onSelect = vi.fn();
    render(<MatchRow {...base} matchType="exact" selected onSelect={onSelect} />);
    const row = screen.getByRole("option", { selected: true });
    await userEvent.click(row);
    expect(onSelect).toHaveBeenCalledOnce();
  });
});
