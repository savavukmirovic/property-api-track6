import type { FormEvent, ReactNode } from "react";

import { Button } from "../../primitives/Button/Button";
import { Callout } from "../../primitives/Callout/Callout";
import { Skeleton } from "../../primitives/Skeleton/Skeleton";
import { Eyebrow } from "../../primitives/Text/Text";
import { TextField } from "../../primitives/TextField/TextField";
import { MatchRow } from "../MatchRow/MatchRow";
import type { MatchType } from "../MatchRow/MatchRow";
import s from "./SearchResults.module.css";

export type Match = {
  id: string;
  label: string;
  detail: string;
  bbl?: string;
  confidence: number;
  matchType: MatchType;
};

export type SearchState =
  | { status: "idle" }
  | { status: "loading" }
  | { status: "results"; matches: readonly Match[] }
  | { status: "empty"; query: string }
  | { status: "failed"; onRetry: () => void };

export const BOROUGHS = ["Manhattan", "Brooklyn", "Queens", "Bronx", "Staten Island"] as const;
export type Borough = (typeof BOROUGHS)[number];

export type SearchResultsProps = {
  state: SearchState;
  /** Referenced by the input's `aria-controls`. */
  listboxId: string;
  /** Index of the keyboard-active row. */
  selectedIndex: number;
  onSelect: (match: Match) => void;
  onSuggestBorough: (borough: Borough) => void;
  onBblSubmit: (bbl: string) => void;
  density?: "web" | "mobile";
};

export function SearchResults({
  state,
  listboxId,
  selectedIndex,
  onSelect,
  onSuggestBorough,
  onBblSubmit,
  density = "web",
}: SearchResultsProps): ReactNode {
  switch (state.status) {
    case "idle":
      return null;
    case "loading":
      return <Skeleton label="Loading matches" rows={3} />;
    case "results":
      return (
        <div role="listbox" id={listboxId} aria-label="Matches" className={s["listbox"]}>
          {state.matches.map((match, index) => (
            <MatchRow
              key={match.id}
              id={`${listboxId}-${match.id}`}
              label={match.label}
              detail={match.detail}
              {...(match.bbl === undefined ? {} : { bbl: match.bbl })}
              confidence={match.confidence}
              matchType={match.matchType}
              selected={index === selectedIndex}
              onSelect={() => onSelect(match)}
              density={density}
            />
          ))}
        </div>
      );
    case "empty": {
      const submitBbl = (event: FormEvent<HTMLFormElement>): void => {
        event.preventDefault();
        const value = new FormData(event.currentTarget).get("bbl");
        if (typeof value === "string" && value.trim()) {
          onBblSubmit(value.trim());
        }
      };
      return (
        <div className={s["empty"]}>
          <Eyebrow tone="brand">No results</Eyebrow>
          <p className={s["query"]}>No matches for “{state.query}”</p>
          <p className={s["suggest"]}>Try adding a borough:</p>
          <div className={s["chips"]}>
            {BOROUGHS.map((borough) => (
              <Button key={borough} variant="chip" onClick={() => onSuggestBorough(borough)}>
                {borough}
              </Button>
            ))}
          </div>
          <form onSubmit={submitBbl}>
            <TextField
              label="Or enter a BBL"
              name="bbl"
              inputMode="numeric"
              placeholder="10-digit BBL, e.g. 1008350035"
              density={density}
            />
          </form>
        </div>
      );
    }
    case "failed":
      return (
        <Callout
          variant="alert"
          eyebrow="Request failed"
          title="We couldn’t reach the address service."
          action={
            <Button variant="danger" onClick={state.onRetry}>
              Try again
            </Button>
          }
        >
          This is not “no results” — we don’t know yet. Your search is kept.
        </Callout>
      );
    default: {
      const unreachable: never = state;
      return unreachable;
    }
  }
}
