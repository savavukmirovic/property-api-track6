import type { Meta, StoryObj } from "@storybook/nextjs-vite";

import { StatusDot } from "./StatusDot";

const meta = {
  title: "Primitives/StatusDot",
  component: StatusDot,
  args: { tone: "loaded" },
} satisfies Meta<typeof StatusDot>;

export default meta;
type Story = StoryObj<typeof meta>;

export const Loaded: Story = {};
export const Empty: Story = { args: { tone: "empty" } };
export const Stale: Story = { args: { tone: "stale" } };
export const Failed: Story = { args: { tone: "failed" } };
