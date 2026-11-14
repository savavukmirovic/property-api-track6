import type { ReactNode } from "react";

import { cx } from "../../lib/cx";
import s from "./PageContainer.module.css";

export type PageContainerProps = {
  width: "search" | "profile";
  as?: "main" | "div";
  children: ReactNode;
};

export function PageContainer({ width, as: Element = "main", children }: PageContainerProps): ReactNode {
  return <Element className={cx(s["container"], s[width])}>{children}</Element>;
}
