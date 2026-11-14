"use client";

import { ChevronDown, RotateCw } from "lucide-react";
import { useId, useState } from "react";
import type { ReactNode } from "react";

import { cx } from "../../lib/cx";
import { formatAsOf } from "../../lib/formatAsOf";
import { IconButton } from "../../primitives/IconButton/IconButton";
import { StatusDot } from "../../primitives/StatusDot/StatusDot";
import type { StatusTone } from "../../primitives/StatusDot/StatusDot";
import panel from "./DataPanel.module.css";
import s from "./DataPanelMobile.module.css";
import { PanelBody } from "./PanelParts";
import type { DataPanelProps, PanelState } from "./types";

type Collapsible<T> = Exclude<PanelState<T>, { status: "loading" | "failed" }>;

function shortText<T>(state: Collapsible<T>): string {
  switch (state.status) {
    case "loaded":
      return formatAsOf(state.asOf, "short");
    case "stale":
      return state.lagLabel.charAt(0).toUpperCase() + state.lagLabel.slice(1);
    case "empty":
      return "No records";
    default: {
      const unreachable: never = state;
      return unreachable;
    }
  }
}

/** Mobile density: one row per panel, collapsed by default. Failed rows never collapse. */
export function DataPanelMobile<T>(props: DataPanelProps<T>): ReactNode {
  const { title, state } = props;
  const [open, setOpen] = useState(false);
  const bodyId = useId();
  const surface = cx(s["panel"], panel[state.status]);

  if (state.status === "loading") {
    return (
      <section aria-label={title} aria-busy="true" className={surface}>
        <div className={s["row"]}>
          <h2 className={s["title"]}>{title}</h2>
          <span className={cx(s["state"], s["loadingText"])}>Loading…</span>
        </div>
      </section>
    );
  }

  if (state.status === "failed") {
    return (
      <section aria-label={title} className={surface}>
        <div className={s["row"]}>
          <h2 className={s["title"]}>{title}</h2>
          <span className={cx(s["state"], s["failedText"])}>
            <StatusDot tone="failed" />
            Couldn’t load — not “none”
          </span>
          <IconButton
            tone="failed"
            label={`Retry ${title}`}
            icon={<RotateCw />}
            onClick={state.onRetry}
          />
        </div>
        <div className={s["body"]}>
          <PanelBody {...props} showRetry={false} />
        </div>
      </section>
    );
  }

  const tone: StatusTone = state.status;
  return (
    <section aria-label={title} className={surface}>
      <h2 className={s["heading"]}>
        <button
          type="button"
          className={s["row"]}
          aria-expanded={open}
          aria-controls={bodyId}
          onClick={() => setOpen((value) => !value)}
        >
          <span className={s["title"]}>{title}</span>
          <span className={cx(s["state"], s[`${tone}Text`])}>
            <StatusDot tone={tone} />
            {shortText(state)}
          </span>
          <ChevronDown aria-hidden className={cx(s["chevron"], open && s["chevronOpen"])} />
        </button>
      </h2>
      <div id={bodyId} hidden={!open} className={s["body"]}>
        <PanelBody {...props} />
      </div>
    </section>
  );
}
