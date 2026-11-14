"use client";

import {
  AppHeader,
  DataPanel,
  Meta,
  PageContainer,
  PanelGrid,
  ProfileNotFound,
  PropertyHeader,
  RiskScoreCard,
  RiskUnavailable,
} from "@property/ui";
import type { MatchType } from "@property/ui";
import { useRouter, useSearchParams } from "next/navigation";
import { useMemo } from "react";

import { useAuth } from "@/features/auth/AuthProvider";
import { ApiError, saveWatchlist } from "@/lib/api";

import {
  OwnershipBody,
  PermitsBody,
  SalesBody,
  ViolationsBody,
  ZoningBody,
} from "./panels/bodies";
import { toPanelState } from "./toPanelState";
import { useProperty } from "./useProperty";

const NAV = [
  { key: "search", href: "/", label: "Search" },
  { key: "watchlist", href: "/watchlist", label: "Watchlist" },
] as const;

const SALE_CAVEAT =
  "Co-op transfers are absent from ACRIS, and condo unit sales sit on unit lots. Treat this history as incomplete.";

const BOROUGH_LABEL: Record<string, string> = {
  manhattan: "Manhattan",
  bronx: "Bronx",
  brooklyn: "Brooklyn",
  queens: "Queens",
  staten_island: "Staten Island",
};

export function PropertyProfileView({ bbl }: { bbl: string }): React.ReactElement {
  const query = useProperty(bbl);
  const router = useRouter();
  const params = useSearchParams();
  const { user } = useAuth();

  const matchParam = params.get("match");
  const matchType =
    matchParam === "exact" || matchParam === "fallback"
      ? (matchParam satisfies MatchType)
      : undefined;

  const isNotFound =
    query.isError &&
    query.error instanceof ApiError &&
    (query.error.kind === "not_found" || query.error.status === 404);

  const drivers = useMemo((): [string, ...string[]] | undefined => {
    const labels = query.data?.risk.drivers.map((driver) => driver.label) ?? [];
    return labels[0] ? [labels[0], ...labels.slice(1)] : undefined;
  }, [query.data?.risk.drivers]);

  const refetch = (): void => {
    void query.refetch();
  };

  const profile = query.data;
  const riskAsOf = profile?.panels.violations.asOf ?? profile?.composedAt.slice(0, 10) ?? new Date().toISOString();

  const onSave = (): void => {
    if (!user) {
      router.push(`/login?returnTo=${encodeURIComponent(`/properties/${bbl}`)}`);
      return;
    }
    void (async () => {
      try {
        await saveWatchlist(bbl);
        router.push("/watchlist");
      } catch (err) {
        if (err instanceof ApiError && err.status === 401) {
          router.push(`/login?returnTo=${encodeURIComponent(`/properties/${bbl}`)}`);
        }
      }
    })();
  };

  return (
    <>
      <AppHeader container="profile" links={NAV} active="search" />
      <PageContainer width="profile">
        <PropertyHeader
          address={profile?.address ?? `BBL ${bbl}`}
          borough={profile ? (BOROUGH_LABEL[profile.borough] ?? profile.borough) : "New York City"}
          bbl={bbl}
          bin={profile?.bin_list[0] ?? undefined}
          matchType={matchType}
          backHref="/"
          reportHref={`/properties/${bbl}/report`}
          onSave={onSave}
        />
        {isNotFound ? (
          <ProfileNotFound bbl={bbl} onBack={() => router.push("/")} />
        ) : query.isError ? (
          <RiskUnavailable onRetry={refetch} />
        ) : drivers ? (
          <RiskScoreCard score={query.data?.risk.score ?? 0} drivers={drivers} asOf={riskAsOf} />
        ) : null}
        <PanelGrid>
          <DataPanel
            title="Ownership"
            source="PLUTO · ACRIS"
            state={toPanelState(
              query,
              {
                thing: "ownership",
                sourceLabel: "PLUTO / ACRIS",
                panel: "ownership",
                pickData: (p) => p,
                isUnavailable: (p) => p.ownership === null,
                isEmpty: () => false,
              },
              refetch,
            )}
            renderData={(p) => <OwnershipBody profile={p} />}
          />
          <DataPanel
            title="Zoning"
            source="PLUTO"
            state={toPanelState(
              query,
              {
                thing: "zoning",
                sourceLabel: "PLUTO",
                panel: "zoning",
                pickData: (p) => p,
                isUnavailable: (p) => p.zoning === null,
                isEmpty: () => false,
              },
              refetch,
            )}
            renderData={(p) => <ZoningBody profile={p} />}
          />
          <DataPanel
            title="Sale history"
            source="ACRIS"
            caveat={SALE_CAVEAT}
            state={toPanelState(
              query,
              {
                thing: "sales",
                sourceLabel: "ACRIS",
                panel: "sales",
                pickData: (p) => p,
                isUnavailable: (p) => p.sales === null,
                isEmpty: (p) => (p.sales?.length ?? 0) === 0,
              },
              refetch,
            )}
            renderData={(p) => <SalesBody profile={p} />}
          />
          <DataPanel
            title="Permits"
            source="DOB"
            state={toPanelState(
              query,
              {
                thing: "permits",
                sourceLabel: "DOB",
                panel: "permits",
                pickData: (p) => p,
                isUnavailable: (p) => p.permits === null,
                isEmpty: (p) => (p.permits?.length ?? 0) === 0,
              },
              refetch,
            )}
            renderData={(p) => <PermitsBody profile={p} />}
          />
          <DataPanel
            title="Violations"
            source="ECB · HPD · DOB"
            state={toPanelState(
              query,
              {
                thing: "violations",
                sourceLabel: "ECB · HPD · DOB",
                panel: "violations",
                pickData: (p) => p,
                isUnavailable: (p) =>
                  p.violations.dob === null && p.violations.ecb === null && p.violations.hpd === null,
                isEmpty: (p) =>
                  (p.violations.dob?.length ?? 0) +
                    (p.violations.ecb?.length ?? 0) +
                    (p.violations.hpd?.length ?? 0) ===
                  0,
              },
              refetch,
            )}
            renderData={(p) => <ViolationsBody profile={p} />}
          />
        </PanelGrid>
        <Meta>Five panels, four different truths. Every section is dated by its own source.</Meta>
      </PageContainer>
    </>
  );
}