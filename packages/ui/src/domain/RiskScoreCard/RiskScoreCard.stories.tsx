import type { Meta, StoryObj } from "@storybook/nextjs-vite";
import { fn } from "storybook/test";

import { RiskScoreCard, RiskUnavailable } from "./RiskScoreCard";

const meta = {
  title: "Domain/RiskScoreCard",
  component: RiskScoreCard,
  args: {
    score: 62,
    drivers: ["3 open ECB violations", "1 HPD class C violation", "Permit expired 2024"],
    asOf: "2026-08-12",
  },
  decorators: [
    (Story) => (
      <div style={{ maxWidth: "var(--layout-container-profile)" }}>
        <Story />
      </div>
    ),
  ],
} satisfies Meta<typeof RiskScoreCard>;

export default meta;
type Story = StoryObj<typeof meta>;

export const Web: Story = {};
export const Mobile: Story = { args: { density: "mobile" } };
export const Unavailable: Story = { render: () => <RiskUnavailable onRetry={fn()} /> };
