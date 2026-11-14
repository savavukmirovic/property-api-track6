import type { Meta, StoryObj } from "@storybook/nextjs-vite";
import { Bookmark, Search, User } from "lucide-react";

import { Card } from "../primitives/Card/Card";
import { PageTitle } from "../primitives/Text/Text";
import { AppHeader } from "./AppHeader/AppHeader";
import { BottomTabBar } from "./BottomTabBar/BottomTabBar";
import { PageContainer } from "./PageContainer/PageContainer";
import { PanelGrid, StateCardGrid } from "./PanelGrid/PanelGrid";

const LINKS = [
  { key: "search", href: "/", label: "Search" },
  { key: "watchlist", href: "/watchlist", label: "Watchlist" },
] as const;

const meta = {
  title: "Layout/AppHeader",
  component: AppHeader,
  args: { container: "search", links: LINKS, active: "search" },
  parameters: { layout: "fullscreen" },
} satisfies Meta<typeof AppHeader>;

export default meta;
type Story = StoryObj<typeof meta>;

export const Header: Story = {};
export const HeaderProfile: Story = { args: { container: "profile", active: "watchlist" } };

export const Page: Story = {
  render: (args) => (
    <>
      <AppHeader {...args} />
      <PageContainer width="search">
        <PageTitle>Find a property</PageTitle>
        <Card elevated>Card content</Card>
      </PageContainer>
    </>
  ),
};

const tiles = ["Ownership", "Zoning", "Sale history", "Permits"].map((name) => (
  <Card key={name}>{name}</Card>
));

export const Panels: Story = {
  parameters: { layout: "padded" },
  render: () => <PanelGrid>{tiles}</PanelGrid>,
};

export const StateCards: Story = {
  parameters: { layout: "padded" },
  render: () => <StateCardGrid>{tiles}</StateCardGrid>,
};

export const TabBar: Story = {
  render: () => (
    <div style={{ maxWidth: "var(--layout-container-search)" }}>
      <BottomTabBar
        active="search"
        items={[
          { key: "search", href: "/", label: "Search", icon: <Search /> },
          { key: "saved", href: "/watchlist", label: "Saved", icon: <Bookmark /> },
          { key: "me", href: "/me", label: "Me", icon: <User /> },
        ]}
      />
    </div>
  ),
};
