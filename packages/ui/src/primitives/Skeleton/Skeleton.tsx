import type { ReactNode } from "react";

import s from "./Skeleton.module.css";

export type SkeletonProps = {
  /** Announced while loading, e.g. "Loading matches". */
  label: string;
  /** `rows` = list placeholder blocks; `lines` = two bare lines inside a panel. */
  variant?: "rows" | "lines";
  rows?: number;
};

export function Skeleton({ label, variant = "rows", rows = 3 }: SkeletonProps): ReactNode {
  if (variant === "lines") {
    return (
      <div role="status" aria-busy="true" aria-label={label} className={s["lines"]}>
        <span className={s["line"]} />
        <span className={s["line2"]} />
      </div>
    );
  }
  return (
    <div role="status" aria-busy="true" aria-label={label} className={s["list"]}>
      {Array.from({ length: rows }, (_, index) => (
        <div key={index} className={s["row"]}>
          <span className={s["line"]} />
          <span className={s["line2"]} />
        </div>
      ))}
    </div>
  );
}
