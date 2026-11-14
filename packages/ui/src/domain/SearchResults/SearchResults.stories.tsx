import type { Meta, StoryObj } from "@storybook/nextjs-vite";
import { fn } from "storybook/test";

import { SearchResults } from "./SearchResults";

const meta = {
  title: "Domain/SearchResults",
  component: SearchResults,
  args: {
    state: { status: "loading" },
    listboxId: "matches",
    selectedIndex: 0,
    onSelect: fn(),
    onSuggestBorough: fn(),
    onBblSubmit: fn(),
  },
  decorators: [
    (Story) => (
      <div style={{ maxWidth: "var(--layout-container-search)" }}>
        <Story />
      </div>
    ),
  ],
} satisfies Meta<typeof SearchResults>;

export default meta;
type Story = StoryObj<typeof meta>;

export const Loading: Story = {};
export const Results: Story = {
  args: {
    state: {
      status: "results",
      matches: [
        {
          id: "1008350035",
          label: "350 5th Ave, Manhattan",
          detail: "BBL 1008350035 · BIN 1015862",
          bbl: "1008350035",
          confidence: 1,
          matchType: "exact",
        },
        {
          id: "3009990001",
          label: "350 5th St, Brooklyn",
          detail: "Fallback match — street matched, house number guessed. Check before you continue.",
          confidence: 0.42,
          matchType: "fallback",
        },
      ],
    },
  },
};
export const Empty: Story = { args: { state: { status: "empty", query: "350 fith avenoo" } } };
export const Failed: Story = { args: { state: { status: "failed", onRetry: fn() } } };
