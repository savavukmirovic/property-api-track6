import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";

import { Button, ButtonLink } from "./Button";

describe("Button", () => {
  it.each(["primary", "secondary", "danger", "dangerOutline", "chip"] as const)(
    "%s is a real button that defaults to type=button",
    (variant) => {
      render(<Button variant={variant}>Go</Button>);
      expect(screen.getByRole("button", { name: "Go" })).toHaveAttribute("type", "button");
    },
  );

  it("passes native props and clicks through", async () => {
    const onClick = vi.fn();
    render(
      <Button variant="primary" size="lg" type="submit" aria-describedby="x" onClick={onClick}>
        Search
      </Button>,
    );
    const button = screen.getByRole("button", { name: "Search" });
    expect(button).toHaveAttribute("type", "submit");
    expect(button).toHaveAttribute("aria-describedby", "x");
    await userEvent.click(button);
    expect(onClick).toHaveBeenCalledOnce();
  });

  it("keeps the icon out of the accessible name", () => {
    render(
      <Button variant="secondary" icon={<svg data-testid="icon" />}>
        Save
      </Button>,
    );
    expect(screen.getByRole("button", { name: "Save" })).toBeInTheDocument();
    expect(screen.getByTestId("icon").parentElement).toHaveAttribute("aria-hidden", "true");
  });
});

describe("ButtonLink", () => {
  it("is a link, not a button", () => {
    render(
      <ButtonLink variant="primary" href="/report">
        Printable report
      </ButtonLink>,
    );
    expect(screen.getByRole("link", { name: "Printable report" })).toHaveAttribute("href", "/report");
    expect(screen.queryByRole("button")).not.toBeInTheDocument();
  });
});
