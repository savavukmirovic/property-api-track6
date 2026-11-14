import { Check, CircleAlert } from "lucide-react";
import type { ReactNode } from "react";

import { cx } from "../../lib/cx";
import { Pill } from "../../primitives/Pill/Pill";
import s from "./MatchRow.module.css";

export type MatchType = "exact" | "fallback";

const CONDO_BILLING_LOT = "condo billing lot — sale history may be incomplete";

export function MatchPill({ matchType }: { matchType: MatchType }): ReactNode {
  return matchType === "exact" ? (
    <Pill family="match" tone="exact" icon={<Check />}>
      Exact
    </Pill>
  ) : (
    <Pill family="match" tone="fallback" icon={<CircleAlert />}>
      Fallback
    </Pill>
  );
}

export type MatchRowProps = {
  /** For `aria-activedescendant` on the search input. */
  id?: string;
  label: string;
  /** "BBL … · BIN …", or for a fallback, what was guessed. */
  detail: string;
  /** Condo billing lots (ending 7501) get a sale-history warning appended. */
  bbl?: string;
  /** 0–1, from GeoSearch via the BFF. */
  confidence: number;
  /** Derived in the BFF. */
  matchType: MatchType;
  selected: boolean;
  onSelect: () => void;
  density?: "web" | "mobile";
};

/** One search result. Exact and fallback differ in colour, border and pill before any click. */
export function MatchRow({
  id,
  label,
  detail,
  bbl,
  confidence,
  matchType,
  selected,
  onSelect,
  density = "web",
}: MatchRowProps): ReactNode {
  const fullDetail = bbl?.endsWith("7501") ? `${detail} · ${CONDO_BILLING_LOT}` : detail;
  return (
    <button
      id={id}
      type="button"
      role="option"
      aria-selected={selected}
      tabIndex={-1}
      onClick={onSelect}
      className={cx(
        s["row"],
        s[matchType],
        selected && s["selected"],
        density === "mobile" && s["mobile"],
      )}
    >
      <span className={s["text"]}>
        <span className={s["label"]}>{label}</span>
        <span className={s["detail"]}>{fullDetail}</span>
      </span>
      <span className={s["side"]}>
        <span className={s["confidence"]}>confidence {confidence.toFixed(2)}</span>
        <MatchPill matchType={matchType} />
      </span>
    </button>
  );
}
