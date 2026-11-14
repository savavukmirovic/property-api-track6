import Link from "next/link";
import { forwardRef } from "react";
import type { ButtonHTMLAttributes, ComponentProps, ReactNode } from "react";

import { cx } from "../../lib/cx";
import s from "./Button.module.css";

export type ButtonVariant = "primary" | "secondary" | "danger" | "dangerOutline" | "chip";
export type ButtonSize = "md" | "lg";

type SharedProps = {
  variant: ButtonVariant;
  /** md = 44px, lg = 52px. */
  size?: ButtonSize;
  /** Leading, decorative icon. */
  icon?: ReactNode;
  /** Layout only: margin or grid placement. */
  className?: string | undefined;
};

export type ButtonProps = ButtonHTMLAttributes<HTMLButtonElement> & SharedProps;

function classes(variant: ButtonVariant, size: ButtonSize, className?: string): string {
  return cx(s["base"], s[size], s[variant], className);
}

function Icon({ icon }: { icon: ReactNode }): ReactNode {
  return icon ? (
    <span aria-hidden className={s["icon"]}>
      {icon}
    </span>
  ) : null;
}

export const Button = forwardRef<HTMLButtonElement, ButtonProps>(function Button(
  { variant, size = "md", icon, className, children, type = "button", ...rest },
  ref,
) {
  return (
    <button ref={ref} type={type} className={classes(variant, size, className)} {...rest}>
      <Icon icon={icon} />
      {children}
    </button>
  );
});

export type ButtonLinkProps = Omit<ComponentProps<typeof Link>, "className"> & SharedProps;

/** Button styles on a real link. Never wrap a `<button>` in a link. */
export const ButtonLink = forwardRef<HTMLAnchorElement, ButtonLinkProps>(function ButtonLink(
  { variant, size = "md", icon, className, children, ...rest },
  ref,
) {
  return (
    <Link ref={ref} className={classes(variant, size, className)} {...rest}>
      <Icon icon={icon} />
      {children}
    </Link>
  );
});
