"use client";

import { Button, Meta, SearchField, SearchResults } from "@property/ui";
import type { Match, SearchState } from "@property/ui";
import { useRouter } from "next/navigation";
import { useCallback, useId, useMemo, useState } from "react";
import type { FormEvent, KeyboardEvent } from "react";

import { parseQueryBbl } from "@/lib/bbl";
import { pushRecentSearch, readRecentSearches, type RecentSearch } from "@/lib/recentSearches";

import { useAddressSearch } from "./useAddressSearch";
import styles from "./SearchBox.module.css";

export function SearchExperience({ initialQuery }: { initialQuery: string }): React.ReactElement {
  const router = useRouter();
  const listboxId = useId();
  const [query, setQuery] = useState(initialQuery);
  const [submitted, setSubmitted] = useState(Boolean(initialQuery.trim()));
  const [selectedIndex, setSelectedIndex] = useState(0);
  const [recent, setRecent] = useState<RecentSearch[]>(() => readRecentSearches());

  const autocomplete = useAddressSearch(query, !submitted, "autocomplete");
  const search = useAddressSearch(query, submitted, "search");
  const active = submitted ? search : autocomplete;

  const matches: readonly Match[] = useMemo(
    () =>
      (active.data ?? []).map((result) => ({
        id: result.bbl,
        label: result.label,
        detail: result.detail,
        bbl: result.bbl,
        confidence: result.confidence,
        matchType: result.matchType,
      })),
    [active.data],
  );

  const searchState: SearchState = useMemo(() => {
    if (!query.trim()) {
      return { status: "idle" };
    }
    if (active.isPending) {
      return { status: "loading" };
    }
    if (active.isError) {
      return { status: "failed", onRetry: () => void active.refetch() };
    }
    if (!active.data || active.data.length === 0) {
      return { status: "empty", query: query.trim() };
    }
    return { status: "results", matches };
  }, [active, matches, query]);

  const openProfile = useCallback(
    (match: Match) => {
      if (!match.bbl) {
        return;
      }
      setRecent(pushRecentSearch({ q: match.label, bbl: match.bbl, label: match.label, at: new Date().toISOString() }));
      const params = new URLSearchParams({
        q: match.label,
        match: match.matchType,
        ...(match.confidence !== undefined ? { confidence: String(match.confidence) } : {}),
      });
      router.push(`/properties/${match.bbl}?${params.toString()}`);
    },
    [router],
  );

  const onSubmit = (event: FormEvent<HTMLFormElement>): void => {
    event.preventDefault();
    const queryBbl = parseQueryBbl(query);
    if (queryBbl) {
      setRecent(
        pushRecentSearch({
          q: query,
          bbl: queryBbl,
          label: `BBL ${queryBbl}`,
          at: new Date().toISOString(),
        }),
      );
      const params = new URLSearchParams({ q: `BBL ${queryBbl}`, match: "exact" });
      router.push(`/properties/${queryBbl}?${params.toString()}`);
      return;
    }
    setSubmitted(true);
    setSelectedIndex(0);
  };

  const onKeyDown = (event: KeyboardEvent<HTMLInputElement>): void => {
    if (event.key === "Escape") {
      setQuery("");
      setSubmitted(false);
      return;
    }
    if (searchState.status !== "results") {
      return;
    }
    if (event.key === "ArrowDown") {
      event.preventDefault();
      setSelectedIndex((index) => Math.min(index + 1, searchState.matches.length - 1));
    }
    if (event.key === "ArrowUp") {
      event.preventDefault();
      setSelectedIndex((index) => Math.max(index - 1, 0));
    }
    if (event.key === "Enter" && searchState.matches[selectedIndex]) {
      event.preventDefault();
      openProfile(searchState.matches[selectedIndex]);
    }
  };

  return (
    <>
      <form role="search" onSubmit={onSubmit} className={styles["form"]}>
        <SearchField
          label="Search an address or BBL"
          id="address"
          name="q"
          value={query}
          onChange={(event) => {
            setQuery(event.target.value);
            setSubmitted(false);
          }}
          onKeyDown={onKeyDown}
          placeholder="e.g. 350 5th Ave, Manhattan"
          className={styles["field"]}
          aria-controls={searchState.status === "results" ? listboxId : undefined}
          aria-activedescendant={
            searchState.status === "results" ? `${listboxId}-${searchState.matches[selectedIndex]?.id}` : undefined
          }
        />
        <Button type="submit" variant="primary" size="lg">
          Search
        </Button>
      </form>
      <SearchResults
        state={searchState}
        listboxId={listboxId}
        selectedIndex={selectedIndex}
        onSelect={openProfile}
        onSuggestBorough={(borough) => setQuery((current) => `${current} ${borough}`.trim())}
        onBblSubmit={(bbl) => {
          const params = new URLSearchParams({ q: `BBL ${bbl}`, match: "exact" });
          router.push(`/properties/${bbl}?${params.toString()}`);
        }}
      />
      {recent.length > 0 && (
        <div className={styles["recent"]}>
          <Meta>Recent searches</Meta>
          <ul className={styles["recentList"]}>
            {recent.map((item) => (
              <li key={item.at}>
                <button
                  type="button"
                  className={styles["recentButton"]}
                  onClick={() => {
                    if (item.bbl) {
                      router.push(`/properties/${item.bbl}`);
                      return;
                    }
                    setQuery(item.q);
                    setSubmitted(true);
                  }}
                >
                  {item.label ?? item.q}
                </button>
              </li>
            ))}
          </ul>
        </div>
      )}
      <Meta>↑ ↓ to move · Enter to open profile · Esc to clear</Meta>
    </>
  );
}