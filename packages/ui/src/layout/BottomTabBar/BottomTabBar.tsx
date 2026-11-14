import Link from "next/link";
import type { ReactNode } from "react";

import { cx } from "../../lib/cx";
import s from "./BottomTabBar.module.css";

export type TabItem = { key: string; href: string; label: string; icon: ReactNode };

export type BottomTabBarProps = {
  /** Exactly three tabs: Search · Saved · Me. */
  items: readonly [TabItem, TabItem, TabItem];
  active: string;
};

/** Mobile only. Keeps navigation in thumb reach. */
export function BottomTabBar({ items, active }: BottomTabBarProps): ReactNode {
  return (
    <nav aria-label="Tabs" className={s["bar"]}>
      <ul className={s["list"]}>
        {items.map((item) => {
          const current = item.key === active;
          return (
            <li key={item.key}>
              <Link
                href={item.href}
                aria-current={current ? "page" : undefined}
                className={cx(s["item"], current && s["active"])}
              >
                <span aria-hidden>{item.icon}</span>
                {item.label}
              </Link>
            </li>
          );
        })}
      </ul>
    </nav>
  );
}
