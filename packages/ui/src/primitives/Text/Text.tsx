import type { ReactNode } from "react";

import { cx } from "../../lib/cx";
import s from "./Text.module.css";

type Heading = "h1" | "h2" | "h3" | "h4";

export type EyebrowProps = {
  tone?: "secondary" | "brand";
  as?: "p" | "span";
  children: ReactNode;
};

export function Eyebrow({ tone = "secondary", as: Element = "p", children }: EyebrowProps): ReactNode {
  return <Element className={cx(s["eyebrow"], s[tone])}>{children}</Element>;
}

export type PageTitleProps = {
  /** Visual style is fixed; keep h1 → h2 order on the page with `as`. */
  as?: Heading;
  id?: string;
  density?: "web" | "mobile";
  children: ReactNode;
};

export function PageTitle({
  as: Element = "h1",
  id,
  density = "web",
  children,
}: PageTitleProps): ReactNode {
  return (
    <Element id={id} className={cx(s["pageTitle"], density === "mobile" && s["pageTitleMobile"])}>
      {children}
    </Element>
  );
}

export type SectionTitleProps = {
  as?: Heading;
  id?: string;
  children: ReactNode;
};

export function SectionTitle({ as: Element = "h2", id, children }: SectionTitleProps): ReactNode {
  return (
    <Element id={id} className={s["sectionTitle"]}>
      {children}
    </Element>
  );
}

export type MetaProps = {
  as?: "p" | "span";
  id?: string;
  children: ReactNode;
};

export function Meta({ as: Element = "p", id, children }: MetaProps): ReactNode {
  return (
    <Element id={id} className={s["meta"]}>
      {children}
    </Element>
  );
}
