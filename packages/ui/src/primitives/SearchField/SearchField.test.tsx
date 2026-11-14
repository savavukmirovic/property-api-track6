import { render, screen } from "@testing-library/react";

import { SearchField } from "./SearchField";

describe("SearchField", () => {
  it("is a labelled search input with autocomplete off", () => {
    render(<SearchField label="Search an address or BBL" hint="↑ ↓ to move" name="q" />);
    const input = screen.getByRole("searchbox", { name: "Search an address or BBL" });
    expect(input).toHaveAttribute("autocomplete", "off");
    expect(input).toHaveAttribute("name", "q");
    expect(input).toHaveAccessibleDescription("↑ ↓ to move");
  });
});
