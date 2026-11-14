import type { ReactNode } from "react";

import { Pill } from "../../primitives/Pill/Pill";

export type FreshnessBadgeProps =
  | { status: "loaded" | "empty" | "failed"; label: string }
  | {
      status: "stale";
      label: string;
      /** The BFF's `stale` verdict: the badge goes solid so age is visible at a glance. */
      escalated?: boolean;
    };

export function FreshnessBadge(props: FreshnessBadgeProps): ReactNode {
  if (props.status === "stale" && props.escalated) {
    return (
      <Pill family="status" tone="stale" escalated>
        {props.label}
      </Pill>
    );
  }
  return (
    <Pill family="status" tone={props.status}>
      {props.label}
    </Pill>
  );
}
