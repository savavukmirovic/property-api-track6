"use client";

import { useQuery } from "@tanstack/react-query";
import {
  AppHeader,
  Button,
  ButtonLink,
  Callout,
  Card,
  FreshnessBadge,
  Meta,
  PageContainer,
  PageTitle,
  Skeleton,
} from "@property/ui";
import { formatAsOf } from "@property/ui";
import Link from "next/link";

import { useEffect } from "react";
import { useRouter } from "next/navigation";

import { ApiError, fetchWatchlist } from "@/lib/api";
import { AuthHeaderActions } from "@/features/auth/AuthHeaderActions";

import styles from "./watchlist.module.css";

const NAV = [
  { key: "search", href: "/", label: "Search" },
  { key: "watchlist", href: "/watchlist", label: "Watchlist" },
] as const;

export function WatchlistView(): React.ReactElement {
  const router = useRouter();
  const watchlist = useQuery({
    queryKey: ["watchlist"],
    queryFn: () => fetchWatchlist(),
    retry: (count, error) => !(error instanceof ApiError && error.status === 401) && count < 2,
  });

  useEffect(() => {
    if (watchlist.error instanceof ApiError && watchlist.error.status === 401) {
      router.replace(`/login?returnTo=${encodeURIComponent("/watchlist")}`);
    }
  }, [watchlist.error, router]);

  return (
    <>
      <AppHeader container="search" links={NAV} active="watchlist" actions={<AuthHeaderActions />} />
      <PageContainer width="search">
        <PageTitle>Watchlist</PageTitle>
        {watchlist.isPending && <Skeleton label="Loading watchlist" rows={3} />}
        {watchlist.isError && (
          <Callout
            variant="alert"
            title="Could not load your watchlist"
            action={
              <Button type="button" variant="danger" onClick={() => void watchlist.refetch()}>
                Retry
              </Button>
            }
          >
            This is not an empty list — we could not reach the server.
          </Callout>
        )}
        {watchlist.data?.length === 0 && (
          <Callout variant="info" lead="No saved properties yet.">
            Save one from any profile.
          </Callout>
        )}
        {watchlist.data && watchlist.data.length > 0 && (
          <ul className={styles["list"]}>
            {watchlist.data.map((item) => (
              <li key={item.bbl}>
                <Card elevated>
                  <strong>{item.address ?? `BBL ${item.bbl}`}</strong>
                  <Meta>
                    {item.borough} · BBL {item.bbl} · saved {formatAsOf(item.savedAt)}
                  </Meta>
                  {item.oldestSourceAsOf && (
                    <FreshnessBadge
                      status="stale"
                      label={`oldest source as of ${formatAsOf(item.oldestSourceAsOf)}`}
                    />
                  )}
                  <div className={styles["actions"]}>
                    <ButtonLink variant="primary" href={`/properties/${item.bbl}`}>
                      Open profile
                    </ButtonLink>
                  </div>
                </Card>
              </li>
            ))}
          </ul>
        )}
        <Meta>
          <Link href="/">Back to search</Link>
        </Meta>
      </PageContainer>
    </>
  );
}