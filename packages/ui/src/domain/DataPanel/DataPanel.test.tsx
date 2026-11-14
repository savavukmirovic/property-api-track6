import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { DataPanel } from "./DataPanel";
import type { PanelState } from "./types";

const renderPanel = (state: PanelState<string>, density: "web" | "mobile" = "web") =>
  render(
    <DataPanel
      title="Violations"
      source="ECB · HPD"
      state={state}
      renderData={(data) => <p>{data}</p>}
      caveat="Co-op transfers are absent."
      density={density}
    />,
  );

describe("DataPanel (web)", () => {
  it("loading shows a busy skeleton and no badge", () => {
    renderPanel({ status: "loading" });
    expect(screen.getByRole("status", { name: "Loading Violations" })).toHaveAttribute(
      "aria-busy",
      "true",
    );
    expect(screen.queryByText(/as of/)).not.toBeInTheDocument();
  });

  it("loaded shows the data, its own as-of date and the caveat", () => {
    renderPanel({ status: "loaded", data: "3 open ECB", asOf: "2026-08-12" });
    expect(screen.getByText("3 open ECB")).toBeInTheDocument();
    expect(screen.getByText("as of 12 Aug 2026")).toBeInTheDocument();
    expect(screen.getByText(/Co-op transfers are absent/)).toBeInTheDocument();
  });

  it("stale shows month and the BFF's lag label", () => {
    renderPanel({
      status: "stale",
      data: "1 permit",
      asOf: "2025-02-01",
      verdict: "lagging",
      lagLabel: "lagging 21 mo",
    });
    expect(screen.getByText("as of Feb 2025 — lagging 21 mo")).toBeInTheDocument();
    expect(screen.getByText(/Co-op transfers are absent/)).toBeInTheDocument();
  });

  it("empty states the absence positively, dated, with no retry", () => {
    renderPanel({ status: "empty", asOf: "2026-08-12", message: "No violations on record." });
    expect(screen.getByText("No violations on record.")).toBeInTheDocument();
    expect(screen.getByText("as of 12 Aug 2026")).toBeInTheDocument();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
    expect(screen.queryByRole("button")).not.toBeInTheDocument();
  });

  it("failed is an alert with a retry, and never shows the empty message", async () => {
    const onRetry = vi.fn();
    renderPanel({ status: "failed", message: "We could not load violations.", onRetry });
    const panel = screen.getByRole("region", { name: "Violations" });
    expect(within(panel).getByRole("alert")).toHaveTextContent("We could not load violations.");
    expect(within(panel).getByText("could not load")).toBeInTheDocument();
    expect(within(panel).queryByText(/as of/)).not.toBeInTheDocument();
    await userEvent.click(within(panel).getByRole("button", { name: "Retry Violations" }));
    expect(onRetry).toHaveBeenCalledOnce();
  });
});

describe("DataPanel (mobile)", () => {
  it("collapses by default and expands on press", async () => {
    renderPanel({ status: "loaded", data: "3 open ECB", asOf: "2026-08-12" }, "mobile");
    const toggle = screen.getByRole("button", { name: /Violations/ });
    expect(toggle).toHaveAttribute("aria-expanded", "false");
    expect(toggle).toHaveTextContent("12 Aug");
    expect(screen.getByText("3 open ECB")).not.toBeVisible();
    await userEvent.click(toggle);
    expect(toggle).toHaveAttribute("aria-expanded", "true");
    expect(screen.getByText("3 open ECB")).toBeVisible();
  });

  it("stale and empty rows carry short state text", () => {
    const { unmount } = renderPanel(
      { status: "stale", data: "x", asOf: "2025-02-01", verdict: "stale", lagLabel: "lagging 21 mo" },
      "mobile",
    );
    expect(screen.getByRole("button", { name: /Lagging 21 mo/ })).toBeInTheDocument();
    unmount();
    renderPanel({ status: "empty", asOf: "2026-08-12", message: "None." }, "mobile");
    expect(screen.getByRole("button", { name: /No records/ })).toBeInTheDocument();
  });

  it("failed is not collapsible and retries from an icon button", async () => {
    const onRetry = vi.fn();
    renderPanel({ status: "failed", message: "We could not load violations.", onRetry }, "mobile");
    expect(screen.queryByRole("button", { expanded: false })).not.toBeInTheDocument();
    expect(screen.getByText("Couldn’t load — not “none”")).toBeVisible();
    expect(screen.getByRole("alert")).toBeVisible();
    await userEvent.click(screen.getByRole("button", { name: "Retry Violations" }));
    expect(onRetry).toHaveBeenCalledOnce();
  });
});
