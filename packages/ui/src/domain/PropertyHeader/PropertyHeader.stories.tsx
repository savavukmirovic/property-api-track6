import type { Meta, StoryObj } from "@storybook/nextjs-vite";
import { fn } from "storybook/test";

import { PropertyHeader } from "./PropertyHeader";

const meta = {
  title: "Domain/PropertyHeader",
  component: PropertyHeader,
  args: {
    address: "350 5th Ave",
    borough: "Manhattan",
    bbl: "1008350035",
    bin: "1015862",
    matchType: "exact",
    backHref: "/",
    reportHref: "/properties/1008350035/report",
    onSave: fn(),
  },
} satisfies Meta<typeof PropertyHeader>;

export default meta;
type Story = StoryObj<typeof meta>;

export const Exact: Story = {};
export const Fallback: Story = { args: { matchType: "fallback" } };
