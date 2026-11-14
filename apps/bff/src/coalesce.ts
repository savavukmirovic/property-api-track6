const inflight = new Map<string, Promise<unknown>>();

/** One upstream fetch per key while concurrent callers wait on the same promise. */
export function coalesce<T>(key: string, run: () => Promise<T>): Promise<T> {
  const existing = inflight.get(key);
  if (existing) {
    return existing as Promise<T>;
  }
  const promise = run().finally(() => {
    inflight.delete(key);
  });
  inflight.set(key, promise);
  return promise;
}