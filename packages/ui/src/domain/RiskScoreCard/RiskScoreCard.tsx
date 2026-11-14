"use client";

import { ChevronDown } from "lucide-react";
import { useId, useState } from "react";
import type { ReactNode } from "react";

import { cx } from "../../lib/cx";
import { formatAsOf } from "../../lib/formatAsOf";
import { Button } from "../../primitives/Button/Button";
import { Callout } from "../../primitives/Callout/Callout";
import { Card } from "../../primitives/Card/Card";
import s from "./RiskScoreCard.module.css";

export type RiskScoreCardProps = {
  /** From the Property API. Never computed in the UI. */
  score: number;
  /** Non-empty: a bare risk number does not compile. */
  drivers: readonly [string, ...string[]];
  asOf: string;
  density?: "web" | "mobile";
};

function Drivers({ drivers, asOf }: Pick<RiskScoreCardProps, "drivers" | "asOf">): ReactNode {
  return (
    <>
      <ul className={s["list"]}>
        {drivers.map((driver) => (
          <li key={driver}>{driver}</li>
        ))}
      </ul>
      <p className={s["footnote"]}>
        Computed once, by the Property API · as of {formatAsOf(asOf)}.
      </p>
    </>
  );
}

export function RiskScoreCard({
  score,
  drivers,
  asOf,
  density = "web",
}: RiskScoreCardProps): ReactNode {
  const [open, setOpen] = useState(false);
  const bodyId = useId();

  if (density === "mobile") {
    return (
      <div>
        <button
          type="button"
          className={s["pill"]}
          aria-expanded={open}
          aria-controls={bodyId}
          onClick={() => setOpen((value) => !value)}
        >
          Risk {score} · {drivers.length} {drivers.length === 1 ? "driver" : "drivers"}
          <ChevronDown aria-hidden className={cx(s["chevron"], open && s["chevronOpen"])} />
        </button>
        <div id={bodyId} hidden={!open} className={s["mobileBody"]}>
          <Drivers drivers={drivers} asOf={asOf} />
        </div>
      </div>
    );
  }

  return (
    <Card as="section" aria-label="Risk score" className={s["card"]}>
      <div className={s["tile"]}>
        <span className={s["score"]}>{score}</span>
        <span className={s["tileLabel"]}>RISK · OF 100</span>
      </div>
      <div className={s["drivers"]}>
        <h2 className={s["heading"]}>Risk drivers</h2>
        <Drivers drivers={drivers} asOf={asOf} />
      </div>
    </Card>
  );
}

/** Risk band is `unknown` — show drivers, not “0 of 100”. */
export function RiskNotScorable({
  drivers,
  asOf,
  onRetry,
}: {
  drivers: readonly string[];
  asOf?: string | null;
  onRetry: () => void;
}): ReactNode {
  return (
    <Callout
      variant="alert"
      title="Risk score not available for this building."
      action={
        <Button variant="danger" onClick={onRetry}>
          Retry
        </Button>
      }
    >
      {drivers.length > 0 ? (
        <ul className={s["list"]}>
          {drivers.map((driver) => (
            <li key={driver}>{driver}</li>
          ))}
        </ul>
      ) : (
        <p>One or more violation sources did not load, so the score cannot be computed.</p>
      )}
      {asOf ? (
        <p className={s["footnote"]}>Violation sources as of {formatAsOf(asOf)}.</p>
      ) : null}
    </Callout>
  );
}

/** Rendered instead of `RiskScoreCard` whenever the profile query failed. */
export function RiskUnavailable({ onRetry }: { onRetry: () => void }): ReactNode {
  return (
    <Callout
      variant="alert"
      title="Risk score unavailable — we couldn’t reach the Property API."
      action={
        <Button variant="danger" onClick={onRetry}>
          Retry all
        </Button>
      }
    >
      Nothing below is a clean record. Every section says what failed.
    </Callout>
  );
}

/** BBL is valid but there is no warehouse profile yet (or this lot is not in PLUTO). */
export function ProfileNotFound({
  bbl,
  onBack,
}: {
  bbl: string;
  onBack: () => void;
}): ReactNode {
  return (
    <Callout
      variant="alert"
      title={`No property profile for BBL ${bbl}.`}
      action={
        <Button variant="secondary" onClick={onBack}>
          Back to search
        </Button>
      }
    >
      GeoSearch may know this lot, but we do not have a due-diligence profile in the warehouse yet. Sections
      below are empty on purpose — not because the API is down.
    </Callout>
  );
}
