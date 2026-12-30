/**
 * Core stub for the Pro demo-media helper.
 *
 * The real `apps/medusa-backend/src/scripts/demo-media.ts` uploads the demo
 * catalog imagery into the Payload media library; it is Pro-only. Core still
 * ships the demo catalog/seed scripts and the images themselves as committed
 * static storefront assets (`apps/storefront/public/images/products/demo/`),
 * so the Core stub keeps the same module surface and resolves every image to
 * its static relative path — no media upload, no Pro dependency.
 *
 * Written by the exporter at the excluded path (release-map.json
 * exportRewrites.core.stubs), never edited in place.
 */

/** Stable path prefix for demo product imagery inside the storefront public dir. */
export const DEMO_MEDIA_PREFIX = "/images/products/demo/";

/** Relative image path → resolved URL. */
export type DemoMediaMap = Record<string, string>;

/**
 * Core no-op: imagery is served straight from the static storefront assets,
 * so there is nothing to upload. Returns the caller's map unchanged.
 */
export async function ensureDemoMedia(
  _fileModule: unknown,
  _relativePaths: Iterable<string>,
  existing: DemoMediaMap = {}
): Promise<DemoMediaMap> {
  return { ...existing };
}

/** Resolve a demo image to its uploaded URL when present, else its static path. */
export function mediaUrl(relative: string, media: DemoMediaMap): string {
  return media[relative] ?? relative;
}
