import { render } from "@testing-library/react";

import { StatusDot } from "./StatusDot";

describe("StatusDot", () => {
  it.each(["loaded", "empty", "stale", "failed"] as const)("%s is hidden from assistive tech", (tone) => {
    const { container } = render(<StatusDot tone={tone} />);
    expect(container.firstElementChild).toHaveAttribute("aria-hidden", "true");
  });
});
