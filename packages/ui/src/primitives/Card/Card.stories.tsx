import type { Meta, StoryObj } from "@storybook/nextjs-vite";

import { Meta as MetaText, SectionTitle } from "../Text/Text";
import { Card } from "./Card";

const meta = {
  title: "Primitives/Card",
  component: Card,
  args: {
    children: (
      <>
        <SectionTitle>Card title</SectionTitle>
        <MetaText>Supporting text on a card surface.</MetaText>
      </>
    ),
  },
} satisfies Meta<typeof Card>;

export default meta;
type Story = StoryObj<typeof meta>;

export const Default: Story = {};
export const Elevated: Story = { args: { elevated: true } };
export const Mobile: Story = { args: { density: "mobile" } };
