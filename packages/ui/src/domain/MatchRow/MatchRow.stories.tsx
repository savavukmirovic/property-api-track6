import type { Meta, StoryObj } from "@storybook/nextjs-vite";
import { fn } from "storybook/test";

import { MatchRow } from "./MatchRow";

const meta = {
  title: "Domain/MatchRow",
  component: MatchRow,
  args: {
    label: "350 5th Ave, Manhattan",
    detail: "BBL 1008350035 · BIN 1015862",
    confidence: 1,
    matchType: "exact",
    selected: false,
    onSelect: fn(),
  },
  decorators: [
    (Story) => (
      <div role="listbox" aria-label="Matches" style={{ maxWidth: "var(--layout-container-search)" }}>
        <Story />
      </div>
    ),
  ],
} satisfies Meta<typeof MatchRow>;

export default meta;
type Story = StoryObj<typeof meta>;

export const Exact: Story = {};
export const ExactSelected: Story = { args: { selected: true } };
export const Fallback: Story = {
  args: {
    label: "350 5th St, Brooklyn",
    detail: "Fallback match — street matched, house number guessed. Check before you continue.",
    confidence: 0.42,
    matchType: "fallback",
  },
};
export const CondoBillingLot: Story = {
  args: { bbl: "1008357501", detail: "BBL 1008357501 · BIN [BIN]" },
};
export const Mobile: Story = { args: { density: "mobile" } };
