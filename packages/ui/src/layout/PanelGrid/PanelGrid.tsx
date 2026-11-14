import type { ReactNode } from "react";

import { cx } from "../../lib/cx";
import s from "./PanelGrid.module.css";

export type GridProps = {
  as?: "div" | "ul";
  children: ReactNode;
};

/** Profile panels: columns of at least 420px, one column on a phone. */
export function PanelGrid({ as: Element = "div", children }: GridProps): ReactNode {
  return <Element className={cx(s["grid"], s["panels"])}>{children}</Element>;
}

/** Same pattern at 280px, for state cards and other narrow tiles. */
export function StateCardGrid({ as: Element = "div", children }: GridProps): ReactNode {
  return <Element className={cx(s["grid"], s["stateCards"])}>{children}</Element>;
}
