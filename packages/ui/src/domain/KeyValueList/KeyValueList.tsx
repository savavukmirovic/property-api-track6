import type { ReactNode } from "react";

import s from "./KeyValueList.module.css";

export type KeyValueItem = { term: string; value: ReactNode };

export function KeyValueList({ items }: { items: readonly KeyValueItem[] }): ReactNode {
  return (
    <dl className={s["list"]}>
      {items.map((item) => (
        <div key={item.term} className={s["pair"]}>
          <dt className={s["term"]}>{item.term}</dt>
          <dd className={s["value"]}>{item.value}</dd>
        </div>
      ))}
    </dl>
  );
}
