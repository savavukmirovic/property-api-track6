import type { Meta, StoryObj } from "@storybook/nextjs-vite";
import { RotateCw } from "lucide-react";
import { fn } from "storybook/test";

import { IconButton } from "./IconButton";

const meta = {
  title: "Primitives/IconButton",
  component: IconButton,
  args: { onClick: fn(), icon: <RotateCw />, label: "Retry violations", tone: "failed" },
} satisfies Meta<typeof IconButton>;

export default meta;
type Story = StoryObj<typeof meta>;

export const Failed: Story = {};
export const Brand: Story = { args: { tone: "brand", label: "Refresh" } };
