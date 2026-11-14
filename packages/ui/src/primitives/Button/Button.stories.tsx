import type { Meta, StoryObj } from "@storybook/nextjs-vite";
import { Bookmark, Printer, RotateCw } from "lucide-react";
import { fn } from "storybook/test";

import { Button, ButtonLink } from "./Button";

const meta = {
  title: "Primitives/Button",
  component: Button,
  args: { onClick: fn(), children: "Search", variant: "primary" },
} satisfies Meta<typeof Button>;

export default meta;
type Story = StoryObj<typeof meta>;

export const Primary: Story = {};
export const PrimaryLarge: Story = { args: { size: "lg" } };
export const Secondary: Story = {
  args: { variant: "secondary", icon: <Bookmark />, children: "Save to watchlist" },
};
export const Danger: Story = { args: { variant: "danger", children: "Try again" } };
export const DangerOutline: Story = {
  args: { variant: "dangerOutline", icon: <RotateCw />, children: "Retry Violations" },
};
export const Chip: Story = { args: { variant: "chip", children: "Brooklyn" } };
export const Link: Story = {
  render: () => (
    <ButtonLink variant="primary" href="/properties/1008350035/report" icon={<Printer />}>
      Printable report
    </ButtonLink>
  ),
};
