import type { ReactNode } from "react";

import { cx } from "../../lib/cx";
import { StatusDot } from "../StatusDot/StatusDot";
import type { StatusTone } from "../StatusDot/StatusDot";
import s from "./Pill.module.css";

export type PillProps =
  | {
      /** Soft status badge with a dot. Stale can escalate to solid. */
      family: "status";
      tone: StatusTone;
      escalated?: false;
      children: ReactNode;
    }
  | { family: "status"; tone: "stale"; escalated: true; children: ReactNode }
  | {
      /** Solid, uppercase match-confidence pill with a leading icon. */
      family: "match";
      tone: "exact" | "fallback";
      icon: ReactNode;
      children: ReactNode;
    };

export function Pill(props: PillProps): ReactNode {
  if (props.family === "match") {
    return (
      <span className={cx(s["pill"], s["match"], s[props.tone])}>
        <span aria-hidden className={s["icon"]}>
          {props.icon}
        </span>
        {props.children}
      </span>
    );
  }
  const toneClass = props.escalated ? s["staleSolid"] : s[props.tone];
  return (
    <span className={cx(s["pill"], s["status"], toneClass)}>
      {!props.escalated && <StatusDot tone={props.tone} />}
      {props.children}
    </span>
  );
}
