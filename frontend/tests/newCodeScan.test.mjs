// The page's half of the new-code check (scripts/new_code_scan.mjs), on a known-bad component
// read by the page's own parser: it finds `any`, the `Any` of lib/http.ts, a cast but not
// `as const` or `satisfies`, and a non-null `!`, each on its line; the comments by line, for the
// directives and the `allowed:` reasons; and each function's first line and length.
import assert from "node:assert/strict";
import { test } from "node:test";
import { parseSync } from "vite";
import { scan } from "../../scripts/new_code_scan.mjs";

const ROW = [
  'import type { Any } from "../lib/http";',
  "",
  "export function Row(props: { rx?: number; data: Any }) {",
  "  const a: any = props.data;",
  "  const b = props.data as number;",
  '  const c = ["x"] as const;',
  "  const d = props.rx!;",
  "  // @ts-ignore",
  "  const e = { n: 1 } satisfies { n: number };",
  "  const f = () => <p>Any receiver will do!</p>;",
  "  return [a, b, c, d, e, f];",
  "}",
].join("\n");

test("finds any and Any, a cast and a non-null on their lines, not as const or the page's words", () => {
  assert.deepEqual(scan(parseSync, "Row.tsx", ROW).hits, [
    ["ts-any", 3, "Any"],
    ["ts-any", 4, "any"],
    ["ts-cast", 5, ""],
    ["ts-non-null", 7, ""],
  ]);
});

test("gives the comments by their line and each function's first line and length", () => {
  const { comments, functions } = scan(parseSync, "Row.tsx", ROW);
  assert.deepEqual(comments, [[8, " @ts-ignore"]]);
  assert.deepEqual(functions, [
    ["Row", 3, 10],
    ["Row.f", 10, 1],
  ]);
});
