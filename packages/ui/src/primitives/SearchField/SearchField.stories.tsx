import type { Meta, StoryObj } from "@storybook/nextjs-vite";

import { SearchField } from "./SearchField";

const meta = {
  title: "Primitives/SearchField",
  component: SearchField,
  args: { label: "Search an address or BBL", placeholder: "e.g. 350 5th Ave, Manhattan" },
} satisfies Meta<typeof SearchField>;

export default meta;
type Story = StoryObj<typeof meta>;

export const Default: Story = {};
export const WithHint: Story = {
  args: { hint: "↑ ↓ to move · Enter to open profile · Esc to clear", defaultValue: "350 5th" },
};
export const Mobile: Story = { args: { density: "mobile" } };
