import type { Meta, StoryObj } from "@storybook/nextjs-vite";
import { Check, CircleAlert } from "lucide-react";

import { Pill } from "./Pill";

const meta = {
  title: "Primitives/Pill",
  component: Pill,
  args: { family: "status", tone: "loaded", children: "as of 12 Aug 2026" },
} satisfies Meta<typeof Pill>;

export default meta;
type Story = StoryObj<typeof meta>;

export const StatusLoaded: Story = {};
export const StatusEmpty: Story = { args: { family: "status", tone: "empty" } };
export const StatusStale: Story = {
  args: { family: "status", tone: "stale", children: "as of Feb 2025 — lagging 21 mo" },
};
export const StatusStaleEscalated: Story = {
  args: { family: "status", tone: "stale", escalated: true, children: "as of Feb 2025 — lagging 21 mo" },
};
export const StatusFailed: Story = {
  args: { family: "status", tone: "failed", children: "could not load" },
  decorators: [
    (Story) => (
      <div style={{ background: "var(--color-state-failed-panel-bg)", padding: "var(--space-3)" }}>
        <Story />
      </div>
    ),
  ],
};
export const MatchExact: Story = {
  args: { family: "match", tone: "exact", icon: <Check />, children: "Exact" },
};
export const MatchFallback: Story = {
  args: { family: "match", tone: "fallback", icon: <CircleAlert />, children: "Fallback" },
};
