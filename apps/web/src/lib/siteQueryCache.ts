/** Tiny in-memory query cache. Keys must include siteId (see cacheKeys). */

export class SiteQueryCache {
  private store = new Map<string, unknown>();

  get<T>(key: string): T | undefined {
    return this.store.get(key) as T | undefined;
  }

  set<T>(key: string, value: T): void {
    this.store.set(key, value);
  }

  has(key: string): boolean {
    return this.store.has(key);
  }

  delete(key: string): void {
    this.store.delete(key);
  }

  clear(): void {
    this.store.clear();
  }

  /** Drop every entry whose key contains the given siteId segment. */
  invalidateSite(siteId: string): void {
    for (const key of [...this.store.keys()]) {
      if (key.includes(siteId)) {
        this.store.delete(key);
      }
    }
  }
}

export const siteQueryCache = new SiteQueryCache();
