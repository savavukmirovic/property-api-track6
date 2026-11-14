import { render, screen } from "@testing-library/react";

import { Eyebrow, Meta, PageTitle, SectionTitle } from "./Text";

describe("Text helpers", () => {
  it("PageTitle is an h1 by default and takes another level", () => {
    render(
      <>
        <PageTitle>Find a property</PageTitle>
        <PageTitle as="h2">Smaller</PageTitle>
      </>,
    );
    expect(screen.getByRole("heading", { level: 1, name: "Find a property" })).toBeInTheDocument();
    expect(screen.getByRole("heading", { level: 2, name: "Smaller" })).toBeInTheDocument();
  });

  it("SectionTitle is an h2 by default", () => {
    render(<SectionTitle>Panel states</SectionTitle>);
    expect(screen.getByRole("heading", { level: 2 })).toHaveTextContent("Panel states");
  });

  it("Eyebrow and Meta render paragraphs", () => {
    render(
      <>
        <Eyebrow>No results</Eyebrow>
        <Meta>helper</Meta>
      </>,
    );
    expect(screen.getByText("No results").tagName).toBe("P");
    expect(screen.getByText("helper").tagName).toBe("P");
  });
});
