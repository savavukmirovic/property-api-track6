import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { IconButton } from "./IconButton";

describe("IconButton", () => {
  it("takes its accessible name from label", async () => {
    const onClick = vi.fn();
    render(<IconButton label="Retry violations" tone="failed" icon={<svg />} onClick={onClick} />);
    await userEvent.click(screen.getByRole("button", { name: "Retry violations" }));
    expect(onClick).toHaveBeenCalledOnce();
  });
});
