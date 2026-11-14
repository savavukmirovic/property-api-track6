const KEY = "property.recentSearches";
const MAX = 8;

export type RecentSearch = {
  q: string;
  bbl?: string;
  label?: string;
  at: string;
};

export function readRecentSearches(): RecentSearch[] {
  if (typeof window === "undefined") {
    return [];
  }
  try {
    const raw = window.sessionStorage.getItem(KEY);
    if (!raw) {
      return [];
    }
    return JSON.parse(raw) as RecentSearch[];
  } catch {
    return [];
  }
}

export function pushRecentSearch(entry: RecentSearch): RecentSearch[] {
  const current = readRecentSearches().filter((item) => item.q !== entry.q);
  const next = [entry, ...current].slice(0, MAX);
  window.sessionStorage.setItem(KEY, JSON.stringify(next));
  return next;
}