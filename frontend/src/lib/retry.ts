/** A screen's file that fails to arrive (a connection reset in a burst, a CSS preload that
 * didn't load) is fetched once more before anyone sees an error; if that fails too, the page
 * reloads once, and only a failure after that reaches the error screen (whose button reloads). */

export const RETRY_MS = 400;
export const RELOAD_KEY = "ws-reloaded-for-a-file";
/** A reload for a missing file counts as done for this long: a file really gone (a tab older
 * than an upgrade) ends at the error screen instead of reloading again and again. */
export const RELOAD_GUARD_MS = 30_000;

export type Page = {
  reload: () => void;
  now: () => number;
  get: (key: string) => string | null;
  set: (key: string, value: string) => void;
  wait: (ms: number) => Promise<void>;
};

const browser: Page = {
  reload: () => location.reload(),
  now: () => Date.now(),
  get: (key) => {
    try {
      return sessionStorage.getItem(key);
    } catch {
      return null;
    }
  },
  set: (key, value) => {
    try {
      sessionStorage.setItem(key, value);
    } catch {
      /* not kept: the guard then can't hold, so don't reload at all */
    }
  },
  wait: (ms) => new Promise((done) => setTimeout(done, ms)),
};

/** Whether the page reloads now: once per RELOAD_GUARD_MS, and only where that can be kept. */
export function reloadOnce(page: Page = browser): boolean {
  const last = Number(page.get(RELOAD_KEY) || 0);
  if (last && page.now() - last < RELOAD_GUARD_MS) return false;
  page.set(RELOAD_KEY, String(page.now()));
  if (page.get(RELOAD_KEY) !== String(page.now())) return false;
  page.reload();
  return true;
}

/** `load` (a lazy screen's import) tried once more after RETRY_MS, then a reload. A CSS preload
 * isn't tried in place: the bundler marks it seen, so a second try would show the screen
 * unstyled; a reload fetches it afresh. */
export function retrying<T>(load: () => Promise<T>, page: Page = browser): () => Promise<T> {
  return () =>
    load()
      .catch((first: unknown) => {
        if (/preload CSS/i.test(String((first as Error)?.message ?? first))) throw first;
        return page.wait(RETRY_MS).then(load);
      })
      .catch((error: unknown) => {
        if (reloadOnce(page)) return new Promise<T>(() => {}); // the reload replaces the page
        throw error;
      });
}
