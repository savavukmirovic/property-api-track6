type CacheEntry<T> = { value: T; expiresAt: number };

const store = new Map<string, CacheEntry<unknown>>();

export function cacheGet<T>(key: string): T | undefined {
  const entry = store.get(key);
  if (!entry) {
    return undefined;
  }
  if (entry.expiresAt <= Date.now()) {
    store.delete(key);
    return undefined;
  }
  return entry.value as T;
}

export function cacheSet<T>(key: string, value: T, ttlMs: number): void {
  store.set(key, { value, expiresAt: Date.now() + ttlMs });
}

export function cacheDelete(key: string): void {
  store.delete(key);
}

export const SOURCE_TTL_MS: Record<string, number> = {
  pluto: 180 * 24 * 60 * 60 * 1000,
  building_footprints: 30 * 24 * 60 * 60 * 1000,
  acris_master: 7 * 24 * 60 * 60 * 1000,
  acris_legals: 7 * 24 * 60 * 60 * 1000,
  acris_parties: 7 * 24 * 60 * 60 * 1000,
  acris_codes: 30 * 24 * 60 * 60 * 1000,
  dob_permits_bis: 24 * 60 * 60 * 1000,
  dob_permits_now: 24 * 60 * 60 * 1000,
  dob_violations: 24 * 60 * 60 * 1000,
  ecb_violations: 24 * 60 * 60 * 1000,
  hpd_violations: 24 * 60 * 60 * 1000,
};

const SEARCH_TTL_MS = 5 * 60 * 1000;

export function searchCacheKey(q: string, mode: string): string {
  return `search:${mode}:${q.toLowerCase()}`;
}

export function searchTtlMs(): number {
  return SEARCH_TTL_MS;
}