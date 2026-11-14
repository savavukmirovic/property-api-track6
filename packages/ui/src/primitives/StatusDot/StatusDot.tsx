import type { ReactNode } from "react";

import { cx } from "../../lib/cx";
import s from "./StatusDot.module.css";

export type StatusTone = "loaded" | "empty" | "stale" | "failed";

/** Decorative. The text beside it carries the meaning. */
export function StatusDot({ tone }: { tone: StatusTone }): ReactNode {
  return <span aria-hidden className={cx(s["dot"], s[tone])} />;
}
