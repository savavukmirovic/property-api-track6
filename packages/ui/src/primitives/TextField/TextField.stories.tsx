import type { Meta, StoryObj } from "@storybook/nextjs-vite";

import { TextField } from "./TextField";

const meta = {
  title: "Primitives/TextField",
  component: TextField,
  args: { label: "Or enter a BBL", placeholder: "10-digit BBL, e.g. 1008350035", inputMode: "numeric" },
} satisfies Meta<typeof TextField>;

export default meta;
type Story = StoryObj<typeof meta>;

export const Default: Story = {};
export const WithHint: Story = { args: { hint: "Borough digit, 5-digit block, 4-digit lot." } };
export const Mobile: Story = { args: { density: "mobile" } };
