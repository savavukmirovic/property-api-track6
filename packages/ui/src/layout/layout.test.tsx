import { render, screen } from "@testing-library/react";

import { AppHeader } from "./AppHeader/AppHeader";
import { BottomTabBar } from "./BottomTabBar/BottomTabBar";
import { PageContainer } from "./PageContainer/PageContainer";
import { PanelGrid, StateCardGrid } from "./PanelGrid/PanelGrid";

describe("AppHeader", () => {
  it("links home and marks the active nav link", () => {
    render(
      <AppHeader
        container="search"
        active="search"
        links={[
          { key: "search", href: "/", label: "Search" },
          { key: "watchlist", href: "/watchlist", label: "Watchlist" },
        ]}
      />,
    );
    expect(screen.getByRole("link", { name: "NYC Due Diligence" })).toHaveAttribute("href", "/");
    expect(screen.getByRole("link", { name: "Search" })).toHaveAttribute("aria-current", "page");
    expect(screen.getByRole("link", { name: "Watchlist" })).not.toHaveAttribute("aria-current");
  });

  it("omits the nav when there are no links", () => {
    render(<AppHeader container="profile" links={[]} />);
    expect(screen.queryByRole("navigation")).not.toBeInTheDocument();
  });
});

describe("BottomTabBar", () => {
  it("renders three tabs with the active one current", () => {
    render(
      <BottomTabBar
        active="saved"
        items={[
          { key: "search", href: "/", label: "Search", icon: <svg /> },
          { key: "saved", href: "/watchlist", label: "Saved", icon: <svg /> },
          { key: "me", href: "/me", label: "Me", icon: <svg /> },
        ]}
      />,
    );
    expect(screen.getAllByRole("link")).toHaveLength(3);
    expect(screen.getByRole("link", { name: "Saved" })).toHaveAttribute("aria-current", "page");
  });
});

describe("PageContainer and grids", () => {
  it("PageContainer is the main landmark by default", () => {
    render(<PageContainer width="search">x</PageContainer>);
    expect(screen.getByRole("main")).toHaveTextContent("x");
  });

  it("grids render lists when asked", () => {
    render(
      <>
        <PanelGrid as="ul">
          <li>a</li>
        </PanelGrid>
        <StateCardGrid as="ul">
          <li>b</li>
        </StateCardGrid>
      </>,
    );
    expect(screen.getAllByRole("list")).toHaveLength(2);
  });
});
