import { render, screen } from "@testing-library/react";

import { KeyValueList } from "./KeyValueList";

describe("KeyValueList", () => {
  it("renders terms and values as a description list", () => {
    render(
      <KeyValueList
        items={[
          { term: "Owner", value: "[OWNER NAME]" },
          { term: "Zoning", value: "C5-3" },
        ]}
      />,
    );
    expect(screen.getAllByRole("term")).toHaveLength(2);
    expect(screen.getAllByRole("definition")).toHaveLength(2);
    expect(screen.getByText("C5-3").tagName).toBe("DD");
  });
});
