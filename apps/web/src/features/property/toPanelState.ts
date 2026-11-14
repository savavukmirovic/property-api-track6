import type { UseQueryResult } from "@tanstack/react-query";
import type { PanelState } from "@property/ui";

import { ApiError } from "@/lib/api";
import type { PanelKey, ShapedPropertyProfile } from "@/lib/bff";

import { emptyPanelCopy, failedApiCopy, failedPanelCopy, profileNotFoundCopy } from "./copy";

type PanelConfig<T> = {
  thing: string;
  sourceLabel: string;
  panel: PanelKey;
  pickData: (profile: ShapedPropertyProfile) => T | undefined;
  isUnavailable: (profile: ShapedPropertyProfile) => boolean;
  isEmpty: (profile: ShapedPropertyProfile) => boolean;
};

export function toPanelState<T>(
  query: UseQueryResult<ShapedPropertyProfile>,
  config: PanelConfig<T>,
  refetch: () => void,
): PanelState<T> {
  if (query.isPending) {
    return { status: "loading" };
  }
  if (query.isError) {
    const notFound =
      query.error instanceof ApiError &&
      (query.error.kind === "not_found" || query.error.status === 404);
    return {
      status: "failed",
      message: notFound ? profileNotFoundCopy(config.thing) : failedApiCopy(config.thing),
      onRetry: refetch,
    };
  }
  const profile = query.data;
  const panel = profile.panels[config.panel];
  if (panel.unavailable || config.isUnavailable(profile)) {
    return {
      status: "failed",
      message: failedPanelCopy(config.thing),
      onRetry: refetch,
    };
  }
  if (config.isEmpty(profile)) {
    const asOf = panel.asOf;
    return {
      status: "empty",
      asOf,
      message: emptyPanelCopy(config.thing, config.sourceLabel, asOf),
    };
  }
  const data = config.pickData(profile);
  if (!data) {
    return {
      status: "failed",
      message: failedPanelCopy(config.thing),
      onRetry: refetch,
    };
  }
  const asOf = panel.asOf ?? "";
  if (!asOf) {
    return {
      status: "failed",
      message: failedPanelCopy(config.thing),
      onRetry: refetch,
    };
  }
  if (panel.freshness !== "fresh" && panel.lagLabel) {
    return {
      status: "stale",
      data,
      asOf,
      verdict: panel.freshness === "stale" ? "stale" : "lagging",
      lagLabel: panel.lagLabel,
    };
  }
  return { status: "loaded", data, asOf };
}