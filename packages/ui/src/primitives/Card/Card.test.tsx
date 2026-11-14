import { render, screen } from "@testing-library/react";

import { Card } from "./Card";

describe("Card", () => {
  it("renders the requested element", () => {
    render(
      <Card as="section" aria-label="Search" elevated>
        content
      </Card>,
    );
    expect(screen.getByRole("region", { name: "Search" })).toHaveTextContent("content");
  });

  it("elevated adds a class the plain card lacks", () => {
    render(
      <>
        <Card>plain</Card>
        <Card elevated>raised</Card>
      </>,
    );
    expect(screen.getByText("plain").className).not.toBe(screen.getByText("raised").className);
  });
});
