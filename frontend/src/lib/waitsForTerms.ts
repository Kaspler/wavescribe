// A refusal that waits for the terms of use, as a request threw it (lib/http.ts's ApiError, or
// anything else carrying the answer's `status` with its `data` or `code`, like the ear's refusal):
// the page's one panel asks for the terms, so the spot that asked says nothing of it and goes back
// to as it was. Nothing is tried again by itself.
import { isTermsRefusal } from "./http";

export function waitsForTerms(e: unknown): boolean {
  if (!e || typeof e !== "object") return false;
  const x = e as { status?: unknown; data?: unknown; code?: unknown };
  return typeof x.status === "number" && isTermsRefusal(x.status, x.data ?? { code: x.code });
}
