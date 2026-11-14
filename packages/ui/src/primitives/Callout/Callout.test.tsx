import { render, screen } from "@testing-library/react";

import { Callout } from "./Callout";

describe("Callout", () => {
  it("info shows a bold lead-in", () => {
    render(
      <Callout variant="info" lead="No saved properties yet.">
        Save one from any profile.
      </Callout>,
    );
    expect(screen.getByText("No saved properties yet.").tagName).toBe("STRONG");
  });

  it("success renders its message", () => {
    render(
      <Callout variant="success" lead="Saved · offline.">
        Last synced 2h ago.
      </Callout>,
    );
    expect(screen.getByText(/Last synced 2h ago/)).toBeInTheDocument();
  });

  it("caveat is always introduced as a coverage caveat", () => {
    render(<Callout variant="caveat">Co-op transfers are absent from ACRIS.</Callout>);
    expect(screen.getByText("Coverage caveat.")).toBeInTheDocument();
  });

  it("alert is announced with eyebrow, title, body and action", () => {
    render(
      <Callout variant="alert" eyebrow="Request failed" title="We couldn’t reach it." action={<button>Try again</button>}>
        Your search is kept.
      </Callout>,
    );
    const alert = screen.getByRole("alert");
    expect(alert).toHaveTextContent("Request failed");
    expect(alert).toHaveTextContent("We couldn’t reach it.");
    expect(alert).toHaveTextContent("Your search is kept.");
    expect(screen.getByRole("button", { name: "Try again" })).toBeInTheDocument();
  });
});
