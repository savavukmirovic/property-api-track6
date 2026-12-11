"use client";

import {
  AppHeader,
  Callout,
  DataPanel,
  Meta,
  PageContainer,
  PanelGrid,
  ProfileNotFound,
  PropertyHeader,
  RiskNotScorable,
  RiskScoreCard,
  RiskUnavailable,
} from "@property/ui";
import type { MatchType } from "@property/ui";
import { useRouter, useSearchParams } from "next/navigation";
import { useMemo } from "react";

import { AuthHeaderActions } from "@/features/auth/AuthHeaderActions";
import { CorrectiveActionsPanel } from "@/features/correctiveActions/CorrectiveActionsPanel";
import { useAuth } from "@/features/auth/AuthProvider";
import { ApiError, saveWatchlist } from "@/lib/api";

import {
  OwnershipBody,
  PermitsBody,
  SalesBody,
  ViolationsBody,
  ZoningBody,
} from "./panels/bodies";
import type { UseQueryResult } from "@tanstack/react-query";

import type { ShapedPropertyProfile } from "@/lib/bff";

import { toPanelState } from "./toPanelState";
import { useProperty } from "./useProperty";
import { violationsSourcesEmpty, violationsSourcesFailed } from "./violationsState";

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
  const { data: profile, isError, isPending, error, refetchFresh } = useProperty(bbl);
  const router = useRouter();
  const params = useSearchParams();
  const { user } = useAuth();

  const matchParam = params.get("match");
  const matchType =
    matchParam === "exact" || matchParam === "fallback"
      ? (matchParam satisfies MatchType)
      : undefined;

  const isNotFound =
    isError && error instanceof ApiError && (error.kind === "not_found" || error.status === 404);

  const riskDriverLabels = useMemo(
    () => profile?.risk.drivers.map((driver) => driver.label) ?? [],
    [profile?.risk.drivers],
  );

  const scorableDrivers = useMemo((): [string, ...string[]] | undefined => {
    return riskDriverLabels[0] ? [riskDriverLabels[0], ...riskDriverLabels.slice(1)] : undefined;
  }, [riskDriverLabels]);

  const refetch = (): void => {
    refetchFresh();
  };

  const riskAsOf = profile?.panels.violations.asOf ?? null;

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

  const queryShim = { isPending, isError, error, data: profile } as UseQueryResult<ShapedPropertyProfile>;

  return (
    <>
      <AppHeader container="profile" links={NAV} active="search" actions={<AuthHeaderActions />} />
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
        ) : isError ? (
          <RiskUnavailable onRetry={refetch} />
        ) : profile?.risk.band === "unknown" ? (
          <RiskNotScorable drivers={riskDriverLabels} asOf={riskAsOf} onRetry={refetch} />
        ) : scorableDrivers && profile ? (
          <RiskScoreCard score={profile.risk.score} drivers={scorableDrivers} asOf={riskAsOf ?? ""} />
        ) : null}
        <PanelGrid>
          <DataPanel
            title="Ownership"
            source="PLUTO · ACRIS"
            state={toPanelState(
              queryShim,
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
              queryShim,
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
              queryShim,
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
              queryShim,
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
              queryShim,
              {
                thing: "violations",
                sourceLabel: "ECB · HPD · DOB",
                panel: "violations",
                pickData: (p) => p,
                isUnavailable: (p) => violationsSourcesFailed(p.violations),
                isEmpty: (p) => violationsSourcesEmpty(p.violations),
              },
              refetch,
            )}
            renderData={(p) => <ViolationsBody profile={p} />}
          />
        </PanelGrid>
        <CorrectiveActionsPanel bbl={bbl} />
        {profile && profile.coverageCaveats.length > 0 ? (
          <Callout variant="caveat">
            <p>
              <strong>Coverage notes.</strong>
            </p>
            <ul>
              {profile.coverageCaveats.map((caveat) => (
                <li key={caveat}>{caveat}</li>
              ))}
            </ul>
          </Callout>
        ) : null}
        <Meta>Five panels, four different truths. Every section is dated by its own source.</Meta>
      </PageContainer>
    </>
  );
}