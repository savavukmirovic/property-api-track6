import { CircleCheck, TriangleAlert } from "lucide-react";
import type { ReactNode } from "react";

import { cx } from "../../lib/cx";
import { formatAsOf } from "../../lib/formatAsOf";
import { Button } from "../../primitives/Button/Button";
import { Callout } from "../../primitives/Callout/Callout";
import { Skeleton } from "../../primitives/Skeleton/Skeleton";
import { FreshnessBadge } from "../FreshnessBadge/FreshnessBadge";
import s from "./DataPanel.module.css";
import type { DataPanelProps, PanelState } from "./types";

export function PanelBadge<T>({ state }: { state: PanelState<T> }): ReactNode {
  switch (state.status) {
    case "loading":
      return null;
    case "loaded":
      return <FreshnessBadge status="loaded" label={`as of ${formatAsOf(state.asOf)}`} />;
    case "stale":
      return (
        <FreshnessBadge
          status="stale"
          escalated={state.verdict === "stale"}
          label={`as of ${formatAsOf(state.asOf, "month")} — ${state.lagLabel}`}
        />
      );
    case "empty":
      return (
        <FreshnessBadge
          status="empty"
          label={state.asOf ? `as of ${formatAsOf(state.asOf)}` : "no records"}
        />
      );
    case "failed":
      return <FreshnessBadge status="failed" label="could not load" />;
    default: {
      const unreachable: never = state;
      return unreachable;
    }
  }
}

type BodyProps<T> = Pick<DataPanelProps<T>, "title" | "state" | "renderData" | "caveat"> & {
  /** Mobile shows the failure in its row and retries from an icon button. */
  showRetry?: boolean;
};

export function PanelBody<T>({
  title,
  state,
  renderData,
  caveat,
  showRetry = true,
}: BodyProps<T>): ReactNode {
  switch (state.status) {
    case "loading":
      return <Skeleton variant="lines" label={`Loading ${title}`} />;
    case "loaded":
    case "stale":
      return (
        <div className={s["data"]}>
          {renderData(state.data)}
          {caveat && <Callout variant="caveat">{caveat}</Callout>}
        </div>
      );
    case "empty":
      return (
        <div className={s["data"]}>
          <p className={cx(s["message"], s["emptyMessage"])}>
            <CircleCheck aria-hidden />
            <span>{state.message}</span>
          </p>
          {caveat && <Callout variant="caveat">{caveat}</Callout>}
        </div>
      );
    case "failed":
      return (
        <div className={s["failedBody"]}>
          <p role="alert" className={cx(s["message"], s["failedMessage"])}>
            <TriangleAlert aria-hidden />
            <span>{state.message}</span>
          </p>
          {showRetry && (
            <Button variant="dangerOutline" onClick={state.onRetry}>
              Retry {title}
            </Button>
          )}
        </div>
      );
    default: {
      const unreachable: never = state;
      return unreachable;
    }
  }
}
