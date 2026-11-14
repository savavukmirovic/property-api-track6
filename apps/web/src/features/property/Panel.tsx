"use client";

import type { ReactNode } from "react";

import type { PropertyProfile } from "./profile";
import styles from "./Panel.module.css";

export type ProfileBbl = PropertyProfile["bbl"];

type LoadedState = {
  status: "loaded";
  asOf: string;
  children: ReactNode;
};

type EmptyState = {
  status: "empty";
};

type StaleState = {
  status: "stale";
  asOf: string;
  children: ReactNode;
};

type FailedState = {
  status: "failed";
  onRetry: () => void;
};

export type PanelState = LoadedState | EmptyState | StaleState | FailedState;

export type PanelProps = {
  title: string;
  source: string;
  state: PanelState;
};

const borderClass = {
  loaded: styles["loaded"],
  empty: styles["empty"],
  stale: styles["stale"],
  failed: styles["failed"],
} as const;

export function Panel({ title, source, state }: PanelProps): React.ReactElement {
  return (
    <section aria-label={title} className={`${styles["panel"]} ${borderClass[state.status]}`}>
      <header className={styles["header"]}>
        <span>
          {title}
          <span className={styles["source"]}> · {source}</span>
        </span>
        <Freshness state={state} />
      </header>
      <Body state={state} />
    </section>
  );
}

function Freshness({ state }: { state: PanelState }): React.ReactElement {
  if (state.status === "loaded") {
    return <span className={styles["toneLoaded"]}>as of {state.asOf}</span>;
  }
  if (state.status === "stale") {
    return <span className={styles["toneStale"]}>as of {state.asOf} — lagging</span>;
  }
  if (state.status === "empty") {
    return <span className={styles["toneEmpty"]}>Empty</span>;
  }
  return <span className={styles["toneFailed"]}>Failed</span>;
}

function Body({ state }: { state: PanelState }): React.ReactElement {
  if (state.status === "empty") {
    return <p className={styles["toneEmpty"]}>No records found</p>;
  }
  if (state.status === "failed") {
    return (
      <div className={styles["failedBlock"]}>
        <p className={styles["toneFailed"]}>Could not load — retry</p>
        <button type="button" className={styles["retry"]} onClick={state.onRetry}>
          Retry
        </button>
      </div>
    );
  }
  return <div className={styles["body"]}>{state.children}</div>;
}
