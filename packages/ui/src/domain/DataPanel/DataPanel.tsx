import type { ReactNode } from "react";

import { cx } from "../../lib/cx";
import s from "./DataPanel.module.css";
import { DataPanelMobile } from "./DataPanelMobile";
import { PanelBadge, PanelBody } from "./PanelParts";
import type { DataPanelProps } from "./types";

/**
 * One data section of a profile. Renders exactly one of loading, loaded, stale,
 * empty or failed — and failed never looks like empty.
 */
export function DataPanel<T>(props: DataPanelProps<T>): ReactNode {
  if (props.density === "mobile") {
    return <DataPanelMobile {...props} />;
  }
  const { title, source, state } = props;
  return (
    <section aria-label={title} className={cx(s["panel"], s[state.status])}>
      <header className={s["header"]}>
        <div className={s["heading"]}>
          <h2 className={s["title"]}>{title}</h2>
          <span className={s["source"]}>{source}</span>
        </div>
        <PanelBadge state={state} />
      </header>
      <PanelBody {...props} />
    </section>
  );
}
