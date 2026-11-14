import type { Meta, StoryObj } from "@storybook/nextjs-vite";

import { FreshnessBadge } from "./FreshnessBadge";

const meta = {
  title: "Domain/FreshnessBadge",
  component: FreshnessBadge,
  args: { status: "loaded", label: "as of 12 Aug 2026" },
} satisfies Meta<typeof FreshnessBadge>;

export default meta;
type Story = StoryObj<typeof meta>;

export const Loaded: Story = {};
export const Empty: Story = { args: { status: "empty" } };
export const Lagging: Story = { args: { status: "stale", label: "as of Feb 2025 — lagging 3 mo" } };
export const Stale: Story = {
  args: { status: "stale", escalated: true, label: "as of Feb 2025 — lagging 21 mo" },
};
export const Failed: Story = { args: { status: "failed", label: "could not load" } };
