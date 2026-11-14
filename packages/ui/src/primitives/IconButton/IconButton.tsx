import { forwardRef } from "react";
import type { ButtonHTMLAttributes, ReactNode } from "react";

import { cx } from "../../lib/cx";
import s from "./IconButton.module.css";

export type IconButtonProps = Omit<
  ButtonHTMLAttributes<HTMLButtonElement>,
  "aria-label" | "children"
> & {
  /** The accessible name. An icon alone says nothing to a screen reader. */
  label: string;
  icon: ReactNode;
  tone: "brand" | "failed";
  className?: string | undefined;
};

export const IconButton = forwardRef<HTMLButtonElement, IconButtonProps>(function IconButton(
  { label, icon, tone, className, type = "button", ...rest },
  ref,
) {
  return (
    <button
      ref={ref}
      type={type}
      aria-label={label}
      className={cx(s["base"], s[tone], className)}
      {...rest}
    >
      <span aria-hidden>{icon}</span>
    </button>
  );
});
