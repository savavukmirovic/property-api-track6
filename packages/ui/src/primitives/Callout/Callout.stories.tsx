import type { Meta, StoryObj } from "@storybook/nextjs-vite";
import { fn } from "storybook/test";

import { Button } from "../Button/Button";
import { Callout } from "./Callout";

const meta = {
  title: "Primitives/Callout",
  component: Callout,
  args: { variant: "info", lead: "No saved properties yet.", children: "Save one from any profile." },
} satisfies Meta<typeof Callout>;

export default meta;
type Story = StoryObj<typeof meta>;

export const Info: Story = {};
export const Success: Story = {
  args: {
    variant: "success",
    lead: "Saved · offline.",
    children: "Last synced 2h ago. Saved profiles show their own as-of dates.",
  },
};
export const Caveat: Story = {
  args: {
    variant: "caveat",
    children:
      "Co-op transfers are absent from ACRIS, and condo unit sales sit on unit lots. Treat this history as incomplete.",
  },
};
export const Alert: Story = {
  args: {
    variant: "alert",
    eyebrow: "Request failed",
    title: "We couldn’t reach the address service.",
    children: "This is not “no results” — we don’t know yet. Your search is kept.",
    action: (
      <Button variant="danger" onClick={fn()}>
        Try again
      </Button>
    ),
  },
};
