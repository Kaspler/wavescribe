// The page's requests to the Wavescribe it runs on all go through `request`: the X-Wavescribe
// header that marks them as the page's, a JSON body, and a refusal thrown as an ApiError carrying
// the server's `code`, `status` and `data`, so the caller branches on `code`. `api`, `get`, `post`
// and `del` take a path under /api/manage, which answers only the Wavescribe machine itself.
// `stream` is one whose answer is read as it comes (Server-Sent Events), refused the same way.
// Reading what a token may read (a stream, audio, a file) is lib/auth.ts `fetchRead`.
//
// A refusal that waits for the terms of use also tells the one panel that asks for them, so it asks
// the same way whichever request was refused; that panel says how at start (`onTermsRefusal`),
// since lib/ can't import it.
//
// `v1` takes an /api/v1 operation by its path and method, typed from the API's description
// (lib/api-types.ts, made by scripts/openapi_types.py). On this machine /api/v1 needs no token:
// the page's own requests are given what the person here may do. Off it, through a proxy, a read
// token is (lib/auth.ts keeps it, `readsWith`); a request carries it only once the server has
// asked for one in this page, since a token sent from here would narrow the page to that token.
import type { V1 } from "./api-types";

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
 * gave one (acknowledge, busy, retune…), the HTTP `status`, the whole answer as `data`, and
 * its Retry-After header, when it sent one. */
export class ApiError extends Error {
  readonly code?: string;
  readonly status: number;
  readonly data: Any;
  readonly retryAfter: string | null;
  constructor(message: string, data: Any, status: number, retryAfter: string | null = null) {
    super(message);
    this.code = typeof data?.code === "string" ? data.code : undefined;
    this.data = data;
    this.status = status;
    this.retryAfter = retryAfter;
  }
}

/** An answer that says a read token is needed (401): the reading page's `token_required`, or
 * /api/v1's code for no token or one it doesn't take. */
export function wantsToken(status: number, data: unknown): boolean {
  if (status !== 401 || !data || typeof data !== "object") return false;
  const d = data as { token_required?: unknown; code?: unknown };
  return d.token_required === true || d.code === "token_required" || d.code === "bad_token";
}

let reader: { token: () => string | null; asked: () => void } = {
  token: () => null,
  asked: () => {},
};
/** The server asked this page for a token: every request carries the kept one from now on. */
let tokenAsked = false;

/** Where the read token kept for this browser comes from, and what the page does when the
 * server asks for one it hasn't got or doesn't take (lib/auth.ts: the token screen). */
export function readsWith(token: () => string | null, asked: () => void) {
  reader = { token, asked };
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

/** What else a request may say: a way to stop waiting for it, that it may go out while the
 * page is being left, and the kind of answer it takes (`Accept`). */
export interface Init {
  signal?: AbortSignal;
  keepalive?: boolean;
  accept?: string;
}

const peek = (r: Response): Promise<unknown> =>
  r
    .clone()
    .json()
    .catch(() => null);

/** Sends one request and gives its response. Asked for a read token, it is sent again once with
 * the kept one, if any; without one, or refused again, the page asks for one (`readsWith`). */
async function exchange(method: Method, url: string, body: unknown, init: Init): Promise<Response> {
  const { accept, ...rest } = init;
  const send = (token: string | null) => {
    const headers: Record<string, string> = { "X-Wavescribe": "1" };
    if (body !== undefined) headers["Content-Type"] = "application/json";
    if (accept) headers.Accept = accept;
    if (token) headers.Authorization = `Bearer ${token}`;
    return fetch(url, {
      method,
      headers,
      body: body === undefined ? undefined : JSON.stringify(body),
      ...rest,
    });
  };
  const sent = tokenAsked ? reader.token() : null;
  let r = await send(sent);
  if (r.status === 401 && wantsToken(r.status, await peek(r))) {
    const kept = reader.token();
    if (!sent && kept) {
      tokenAsked = true;
      r = await send(kept);
    }
    if (r.status === 401 && wantsToken(r.status, await peek(r))) reader.asked();
  }
  return r;
}

/** The refusal `r` is, as an ApiError: the server's words, the page's own for the terms. */
async function refusal(url: string, r: Response): Promise<ApiError> {
  const answer: unknown = await r.json().catch(() => ({}));
  const data = (answer && typeof answer === "object" ? answer : {}) as { error?: unknown };
  const said = typeof data.error === "string" && data.error ? data.error : null;
  const message = noteTermsRefusal(url, r.status, data)
    ? TERMS_WAIT
    : said || `${r.status} ${r.statusText}`;
  return new ApiError(message, data, r.status, r.headers.get("Retry-After"));
}

/** One request: the answer, or an ApiError when the server refuses. Not reaching the server
 * throws as fetch does. */
export async function request<T = Any>(
  method: Method,
  url: string,
  body?: unknown,
  init: Init = {},
): Promise<T> {
  const r = await exchange(method, url, body, init);
  if (!r.ok) throw await refusal(url, r);
  return (await r.json().catch(() => ({}))) as T;
}

/** One request whose answer is read as it comes (Server-Sent Events, by default): the response,
 * or an ApiError when the server refuses, as `request`. */
export async function stream(
  method: Method,
  url: string,
  body?: unknown,
  init: Init = {},
): Promise<Response> {
  const r = await exchange(method, url, body, { accept: "text/event-stream", ...init });
  if (!r.ok) throw await refusal(url, r);
  return r;
}

/** A request to /api/manage, by its path there. */
export const api = <T = Any>(method: Method, path: string, body?: unknown) =>
  request<T>(method, `/api/manage${path}`, body);
export const get = <T = Any>(path: string) => api<T>("GET", path);
export const post = <T = Any>(path: string, body?: unknown) => api<T>("POST", path, body ?? {});
export const del = <T = Any>(path: string) => api<T>("DELETE", path);

/** What a call to an /api/v1 operation is given (lib/api-types.ts): its path's `params`, its
 * `query` and its `body`, each where the operation takes one. */
export type V1Ask<O> = Omit<O, "answer">;
/** What an /api/v1 operation answers. */
export type V1Answer<O> = O extends { answer: infer A } ? A : never;

/** A request to an /api/v1 operation, by its path as the API's description writes it
 * ("/api/v1/stations/{id}"): what it is given and what it answers are checked against the
 * description. Refused, it throws an ApiError as every request does. `init` as `request`'s. */
export function v1<P extends keyof V1, M extends keyof V1[P] & Method>(
  method: M,
  path: P,
  // what it is given may be left out only when nothing in it is required
  ...rest: Partial<V1Ask<V1[P][M]>> extends V1Ask<V1[P][M]>
    ? [ask?: V1Ask<V1[P][M]>, init?: Init]
    : [ask: V1Ask<V1[P][M]>, init?: Init]
): Promise<V1Answer<V1[P][M]>> {
  const { params, query, body } = (rest[0] ?? {}) as {
    params?: Record<string, unknown>;
    query?: Record<string, unknown>;
    body?: unknown;
  };
  return request(method, v1Url(path, params, query), body, rest[1]);
}

/** An /api/v1 address: each `{name}` in `path` filled from `params`, then the query, a list
 * joined with commas as the server reads one; a value left out or null isn't sent. */
export function v1Url(
  path: string,
  params: Record<string, unknown> = {},
  query: Record<string, unknown> = {},
): string {
  const filled = path.replace(/\{(\w+)\}/g, (_, name: string) =>
    encodeURIComponent(String(params[name])),
  );
  const q = new URLSearchParams();
  for (const [name, v] of Object.entries(query))
    if (v != null) q.set(name, Array.isArray(v) ? v.join(",") : String(v));
  const s = q.toString();
  return s ? `${filled}?${s}` : filled;
}
