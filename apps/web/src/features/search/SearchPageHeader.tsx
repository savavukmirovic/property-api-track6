"use client";

import { AppHeader } from "@property/ui";

import { AuthHeaderActions } from "@/features/auth/AuthHeaderActions";

const NAV = [
  { key: "search", href: "/", label: "Search" },
  { key: "watchlist", href: "/watchlist", label: "Watchlist" },
] as const;

export function SearchPageHeader(): React.ReactElement {
  return <AppHeader container="search" links={NAV} active="search" actions={<AuthHeaderActions />} />;
}