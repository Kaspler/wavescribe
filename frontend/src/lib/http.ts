// The page's requests to the Wavescribe it runs on all go through `request`: the X-Wavescribe
// header that marks them as the page's, a JSON body, and a refusal thrown as an ApiError carrying
// the server's `code`, `status` and `data`, so the caller branches on `code`. `api`, `get`, `post`
// and `del` take a path under /api/manage, which answers only the Wavescribe machine itself.
// Reading what a token may read (a stream, audio, a file) is lib/auth.ts `fetchRead`.
//
// A refusal that waits for the terms of use also tells the one panel that asks for them, so it asks
// the same way whichever request was refused; that panel says how at start (`onTermsRefusal`),
// since lib/ can't import it.

/** An answer not yet typed where it is read. */
export type Any = any;

export type Method = "GET" | "POST" | "DELETE";

/** What the page says wherever a request refused for the terms would show its words. Never the
 * server's: they tell a Terminal or an agent how to accept, and here the panel asks (TermsAsk). */
export const TERMS_WAIT =
  "What you asked for waits until you accept the terms of use. Read and accept them first.";

/** A refusal that waits for the terms: always 409 with code "terms". */
export function isTermsRefusal(status: number, data: unknown): boolean {
  return (
    status === 409 &&
    !!data &&
    typeof data === "object" &&
    (data as { code?: unknown }).code === "terms"
  );
}

/** A request the server refused: its words (the page's own for the terms), its `code` when it
 * gave one (acknowledge, busy, retune…), the HTTP `status`, and the whole answer as `data`. */
export class ApiError extends Error {
  readonly code?: string;
  readonly status: number;
  readonly data: Any;
  constructor(message: string, data: Any, status: number) {
    super(message);
    this.code = typeof data?.code === "string" ? data.code : undefined;
    this.data = data;
    this.status = status;
  }
}

let askTerms: (url: string) => void = () => {};

/** How the page asks for the terms when a request to `url` is refused for them. */
export function onTermsRefusal(ask: (url: string) => void) {
  askTerms = ask;
}

/** Asks for the terms when `status` and `data` are a refusal for them; true when they are. */
export function noteTermsRefusal(url: string, status: number, data: unknown): boolean {
  const refused = isTermsRefusal(status, data);
  if (refused) askTerms(url);
  return refused;
}

/** One request: the answer, or an ApiError when the server refuses. Not reaching the server
 * throws as fetch does. */
export async function request<T = Any>(method: Method, url: string, body?: unknown): Promise<T> {
  const headers: Record<string, string> = { "X-Wavescribe": "1" };
  if (body !== undefined) headers["Content-Type"] = "application/json";
  const r = await fetch(url, {
    method,
    headers,
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  const answer: unknown = await r.json().catch(() => ({}));
  if (r.ok) return answer as T;
  const data = (answer && typeof answer === "object" ? answer : {}) as { error?: unknown };
  const said = typeof data.error === "string" && data.error ? data.error : null;
  const message = noteTermsRefusal(url, r.status, data)
    ? TERMS_WAIT
    : said || `${r.status} ${r.statusText}`;
  throw new ApiError(message, data, r.status);
}

/** A request to /api/manage, by its path there. */
export const api = <T = Any>(method: Method, path: string, body?: unknown) =>
  request<T>(method, `/api/manage${path}`, body);
export const get = <T = Any>(path: string) => api<T>("GET", path);
export const post = <T = Any>(path: string, body?: unknown) => api<T>("POST", path, body ?? {});
export const del = <T = Any>(path: string) => api<T>("DELETE", path);
