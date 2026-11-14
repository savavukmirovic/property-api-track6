import type { Meta, StoryObj } from "@storybook/nextjs-vite";

import { Skeleton } from "./Skeleton";

const meta = {
  title: "Primitives/Skeleton",
  component: Skeleton,
  args: { label: "Loading matches" },
} satisfies Meta<typeof Skeleton>;

export default meta;
type Story = StoryObj<typeof meta>;

export const Rows: Story = { args: { rows: 3 } };
export const Lines: Story = { args: { variant: "lines", label: "Loading Zoning" } };
