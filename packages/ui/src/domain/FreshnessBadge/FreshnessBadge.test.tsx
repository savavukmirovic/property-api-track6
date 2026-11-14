import { render, screen } from "@testing-library/react";

import { FreshnessBadge } from "./FreshnessBadge";

describe("FreshnessBadge", () => {
  it.each(["loaded", "empty", "failed"] as const)("%s renders its label", (status) => {
    render(<FreshnessBadge status={status} label={`label ${status}`} />);
    expect(screen.getByText(`label ${status}`)).toBeInTheDocument();
  });

  it("escalated stale uses a different style from lagging", () => {
    render(
      <>
        <FreshnessBadge status="stale" label="lagging" />
        <FreshnessBadge status="stale" label="stale" escalated />
      </>,
    );
    expect(screen.getByText("lagging").className).not.toBe(screen.getByText("stale").className);
  });
});
