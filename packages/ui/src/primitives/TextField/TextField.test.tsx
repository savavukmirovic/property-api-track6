import { render, screen } from "@testing-library/react";

import { TextField } from "./TextField";

describe("TextField", () => {
  it("has a visible label and an associated hint", () => {
    render(<TextField label="Or enter a BBL" hint="10 digits" placeholder="1008350035" />);
    const input = screen.getByLabelText("Or enter a BBL");
    expect(input).toHaveAccessibleDescription("10 digits");
    expect(screen.getByText("Or enter a BBL").tagName).toBe("LABEL");
  });

  it("uses a given id", () => {
    render(<TextField label="Email" id="email" type="email" />);
    expect(screen.getByLabelText("Email")).toHaveAttribute("id", "email");
  });
});
