/** Build guard: the app must be fully offline, so no emitted file may reference a public CDN. */
export const CDN_PATTERN = /cdn\.jsdelivr|unpkg/;

export function findCdnReferences(files: Record<string, string>): string[] {
  return Object.keys(files).filter((name) => CDN_PATTERN.test(files[name]));
}
