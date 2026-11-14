import { Building2 } from "lucide-react";
import Link from "next/link";
import type { ReactNode } from "react";

import { cx } from "../../lib/cx";
import s from "./AppHeader.module.css";

export type NavLink = { key: string; href: string; label: string };

export type AppHeaderProps = {
  /** Matches the page's `PageContainer` width. */
  container: "search" | "profile";
  links: readonly NavLink[];
  /** `key` of the current page's link, if any. */
  active?: string;
  /** Auth actions, e.g. Sign in / Sign out. */
  actions?: ReactNode;
};

export function AppHeader({ container, links, active, actions }: AppHeaderProps): ReactNode {
  return (
    <header className={s["header"]} data-app-chrome>
      <div className={cx(s["inner"], s[container])}>
        <Link href="/" className={s["brand"]}>
          <span aria-hidden className={s["logo"]}>
            <Building2 />
          </span>
          NYC Due Diligence
        </Link>
        <div className={s["end"]}>
          {links.length > 0 && (
            <nav aria-label="Main">
              <ul className={s["nav"]}>
                {links.map((link) => {
                  const current = link.key === active;
                  return (
                    <li key={link.key}>
                      <Link
                        href={link.href}
                        aria-current={current ? "page" : undefined}
                        className={cx(s["link"], current && s["active"])}
                      >
                        {link.label}
                      </Link>
                    </li>
                  );
                })}
              </ul>
            </nav>
          )}
          {actions}
        </div>
      </div>
    </header>
  );
}
