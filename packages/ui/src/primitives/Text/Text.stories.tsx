import type { Meta, StoryObj } from "@storybook/nextjs-vite";

import { Eyebrow, Meta as MetaText, PageTitle, SectionTitle } from "./Text";

const meta = {
  title: "Primitives/Text",
  component: PageTitle,
  args: { children: "Find a property" },
} satisfies Meta<typeof PageTitle>;

export default meta;
type Story = StoryObj<typeof meta>;

export const Title: Story = {};
export const TitleMobile: Story = { args: { density: "mobile" } };
export const Section: Story = { render: () => <SectionTitle>Panel states</SectionTitle> };
export const EyebrowSecondary: Story = { render: () => <Eyebrow>Risk · of 100</Eyebrow> };
export const EyebrowBrand: Story = { render: () => <Eyebrow tone="brand">No results</Eyebrow> };
export const MetaLine: Story = {
  render: () => <MetaText>↑ ↓ to move · Enter to open profile · Esc to clear</MetaText>,
};
