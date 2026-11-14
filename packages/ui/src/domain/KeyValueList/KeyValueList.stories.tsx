import type { Meta, StoryObj } from "@storybook/nextjs-vite";

import { KeyValueList } from "./KeyValueList";

const meta = {
  title: "Domain/KeyValueList",
  component: KeyValueList,
  args: {
    items: [
      { term: "Zoning district", value: "C5-3" },
      { term: "Land use", value: "[LAND USE]" },
      { term: "Year built", value: "[YEAR]" },
    ],
  },
} satisfies Meta<typeof KeyValueList>;

export default meta;
type Story = StoryObj<typeof meta>;

export const Default: Story = {};
