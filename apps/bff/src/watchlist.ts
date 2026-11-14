import { mkdir, readFile, writeFile } from "node:fs/promises";
import path from "node:path";

import type { PropertyProfile, PropertySummary } from "./contract.js";
import { pickSource, freshnessFromSource } from "./freshness.js";

type WatchlistFile = Record<string, PropertySummary[]>;

const DATA_DIR = path.join(process.cwd(), "data");
const WATCHLIST_PATH = path.join(DATA_DIR, "watchlist.json");

async function readStore(): Promise<WatchlistFile> {
  try {
    const raw = await readFile(WATCHLIST_PATH, "utf8");
    return JSON.parse(raw) as WatchlistFile;
  } catch {
    return {};
  }
}

async function writeStore(data: WatchlistFile): Promise<void> {
  await mkdir(DATA_DIR, { recursive: true });
  await writeFile(WATCHLIST_PATH, JSON.stringify(data, null, 2), "utf8");
}

function oldestAsOf(profile: PropertyProfile): string | null {
  const dated = profile.sources
    .map((source) => freshnessFromSource(source).asOf)
    .filter((value): value is string => Boolean(value));
  if (dated.length === 0) {
    return null;
  }
  return dated.sort()[0] ?? null;
}

export async function addToWatchlist(
  userId: string,
  profile: PropertyProfile,
): Promise<PropertySummary> {
  const store = await readStore();
  const list = store[userId] ?? [];
  const existing = list.find((item) => item.bbl === profile.bbl);
  if (existing) {
    return existing;
  }
  const pluto = pickSource(profile.sources, ["pluto"]);
  const entry: PropertySummary = {
    bbl: profile.bbl,
    address: profile.address,
    borough: profile.borough,
    savedAt: new Date().toISOString(),
    oldestSourceAsOf: pluto ? freshnessFromSource(pluto).asOf : oldestAsOf(profile),
  };
  store[userId] = [entry, ...list];
  await writeStore(store);
  return entry;
}

export async function listWatchlist(userId: string): Promise<PropertySummary[]> {
  const store = await readStore();
  return store[userId] ?? [];
}