import type { HTMLAttributes, ReactNode } from "react";

import { cx } from "../../lib/cx";
import s from "./Card.module.css";

export type CardProps = Omit<HTMLAttributes<HTMLElement>, "className" | "style"> & {
  as?: "div" | "section" | "article" | "li";
  /** Shadow. Used for the search card only. */
  elevated?: boolean;
  density?: "web" | "mobile";
  /** Layout only: margin or grid placement. */
  className?: string | undefined;
  children: ReactNode;
};

export function Card({
  as: Element = "div",
  elevated = false,
  density = "web",
  className,
  children,
  ...rest
}: CardProps): ReactNode {
  return (
    <Element
      className={cx(
        s["card"],
        elevated && s["elevated"],
        density === "mobile" && s["mobile"],
        className,
      )}
      {...rest}
    >
      {children}
    </Element>
  );
}
