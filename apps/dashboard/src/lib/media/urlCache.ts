/**
 * A small per-user cache of signed media URLs, held in the server process's memory.
 *
 * WHY: every list/detail page that shows photos asks the API for signed URLs — a hop from
 * Vercel to the VPS and on to Supabase, hundreds of milliseconds, repeated on every visit
 * and every back-navigation. The API already hands out the SAME url for an object for a
 * while (so the phone's HTTP cache can reuse the image); this cache lets repeat views skip
 * the API call altogether.
 *
 * SAFETY
 *   - Keyed by user: an entry is only ever served to the person the API produced it for, so
 *     the API's role gate (e.g. customer photos hidden from workshop roles) is never
 *     bypassed by another user's cached answer.
 *   - Short TTL, well under the API's own URL lifetime, so a url served from here still has
 *     most of its life left.
 *   - Bounded; oldest entry evicted first.
 *
 * Not "use server": that directive only allows async function exports. Plain module.
 */

export interface CachedMediaUrl {
  url: string;
  is_thumb: boolean;
}

interface Entry {
  value: CachedMediaUrl;
  expiresAt: number;
}

export class MediaUrlCache {
  private readonly ttlMs: number;
  private readonly maxEntries: number;
  private readonly now: () => number;
  private readonly entries = new Map<string, Entry>();

  constructor(opts: { ttlMs: number; maxEntries: number; now?: () => number }) {
    this.ttlMs = opts.ttlMs;
    this.maxEntries = Math.max(1, opts.maxEntries);
    this.now = opts.now ?? Date.now;
  }

  private key(userId: string, thumb: boolean, mediaId: string): string {
    return `${userId}|${thumb ? "t" : "f"}|${mediaId}`;
  }

  get(userId: string, thumb: boolean, mediaId: string): CachedMediaUrl | null {
    const k = this.key(userId, thumb, mediaId);
    const entry = this.entries.get(k);
    if (!entry) return null;
    if (this.now() >= entry.expiresAt) {
      this.entries.delete(k);
      return null;
    }
    return entry.value;
  }

  set(userId: string, thumb: boolean, mediaId: string, value: CachedMediaUrl): void {
    if (this.ttlMs <= 0) return;
    const k = this.key(userId, thumb, mediaId);
    this.entries.delete(k); // re-insert so it counts as newest
    this.entries.set(k, { value, expiresAt: this.now() + this.ttlMs });
    while (this.entries.size > this.maxEntries) {
      const oldest = this.entries.keys().next().value;
      if (oldest === undefined) break;
      this.entries.delete(oldest);
    }
  }
}

/**
 * Split `ids` into cache hits and the ids still to fetch. Order of `missing` follows the
 * request; duplicates are dropped. With no user there is nothing to scope a hit to, so
 * everything is missing.
 */
export function splitCached(
  cache: MediaUrlCache,
  userId: string | null,
  thumb: boolean,
  ids: readonly string[],
): { hits: Record<string, CachedMediaUrl>; missing: string[] } {
  const hits: Record<string, CachedMediaUrl> = {};
  const missing: string[] = [];
  for (const id of new Set(ids)) {
    const hit = userId ? cache.get(userId, thumb, id) : null;
    if (hit) hits[id] = hit;
    else missing.push(id);
  }
  return { hits, missing };
}

/** Ten minutes: far inside the API's own reuse window and signed lifetime. */
const TTL_MS = 10 * 60 * 1000;
const MAX_ENTRIES = 2000;

/** The process-wide instance `getMediaUrls` uses. */
export const mediaUrlCache = new MediaUrlCache({ ttlMs: TTL_MS, maxEntries: MAX_ENTRIES });
