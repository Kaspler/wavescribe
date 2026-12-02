// Text the whole page shares. Pure, so it is tested without a page.

/** Disk and download sizes are decimal, as the server, models.toml and the Finder count them:
 * 1 GB is 1000 MB. */
export const MB = 1e6;
export const GB = 1e9;

/** Bytes as the command line says them (units.size_text): 7.9 GB, 340 MB, under 1 MB. */
export function sizeText(n: number): string {
  if (n >= 0.95 * GB) return `${(n / GB).toFixed(1)} GB`;
  return n >= 0.5 * MB ? `${Math.max(1, Math.round(n / MB))} MB` : "under 1 MB";
}

/** `sizeText` with its number and unit kept on one line, for a narrow cell or a running line. */
export const sizeKept = (n: number) => sizeText(n).replace(" ", "\u00a0");

// British English lists leave out the comma before "and", as the page's sentences do.
const LIST = new Intl.ListFormat("en-GB", { style: "long", type: "conjunction" });

/** "A", "A and B", "A, B and C"; "" for none. */
export const andWords = (xs: readonly string[]) => LIST.format(xs.map(String));
