// SPDX-License-Identifier: Apache-2.0
// The page's half of scripts/check_new_code.py. It reads {frontend, files: [{key, path, text}]}
// as JSON on stdin and writes, for each key, what the new-code rules look at, as the page's own
// parser finds it (Vite's `parseSync`, the compiler the page is built with): `any` and the `Any`
// of lib/http.ts, casts other than `as const`, non-null `!`, the comments, and each function's
// first line and length.
import { readFileSync } from "node:fs";
import { createRequire } from "node:module";
import { join } from "node:path";
import { pathToFileURL } from "node:url";

const FUNCTION = /^(FunctionDeclaration|FunctionExpression|ArrowFunctionExpression)$/;
const NAMED_BY_KEY = new Set(["Property", "MethodDefinition", "PropertyDefinition"]);
const NOT_CHILDREN = new Set(["start", "end", "range", "loc", "parent"]);

// The offset each line starts at, and the line (from 1) an offset is on.
function lineStarts(text) {
  const starts = [0];
  for (let i = 0; i < text.length; i++) if (text[i] === "\n") starts.push(i + 1);
  return starts;
}

function lineOf(starts, offset) {
  let lo = 0;
  let hi = starts.length - 1;
  while (lo < hi) {
    const mid = (lo + hi + 1) >> 1;
    if (starts[mid] <= offset) lo = mid;
    else hi = mid - 1;
  }
  return lo + 1;
}

// A function's name: its own, the variable or the key it is given to, or "(anonymous)".
function nameOf(node, parent) {
  if (node.id?.name) return node.id.name;
  if (parent?.type === "VariableDeclarator" && parent.id?.name) return parent.id.name;
  if (NAMED_BY_KEY.has(parent?.type) && parent.key)
    return parent.key.name ?? String(parent.key.value);
  return "(anonymous)";
}

const isConst = (type) => type?.type === "TSTypeReference" && type.typeName?.name === "const";

export function scan(parseSync, path, text) {
  const starts = lineStarts(text);
  const at = (offset) => lineOf(starts, offset);
  const hits = [];
  const functions = [];
  const visit = (node, parent, names) => {
    if (!node || typeof node !== "object") return;
    if (Array.isArray(node)) {
      for (const child of node) visit(child, parent, names);
      return;
    }
    let inner = names;
    if (node.type === "TSAnyKeyword") hits.push(["ts-any", at(node.start), "any"]);
    else if (node.type === "TSTypeReference" && node.typeName?.name === "Any")
      hits.push(["ts-any", at(node.start), "Any"]);
    else if (node.type === "TSAsExpression" && !isConst(node.typeAnnotation))
      hits.push(["ts-cast", at(node.typeAnnotation.start), ""]);
    else if (node.type === "TSTypeAssertion") hits.push(["ts-cast", at(node.start), ""]);
    else if (node.type === "TSNonNullExpression") hits.push(["ts-non-null", at(node.end - 1), ""]);
    else if (FUNCTION.test(node.type)) {
      inner = [...names, nameOf(node, parent)];
      const first = at(node.start);
      functions.push([inner.join("."), first, at(node.end - 1) - first + 1]);
    } else if (node.type === "ClassDeclaration" || node.type === "ClassExpression") {
      inner = [...names, node.id?.name ?? "(class)"];
    }
    for (const key in node) if (!NOT_CHILDREN.has(key)) visit(node[key], node, inner);
  };
  const parsed = parseSync(path, text);
  visit(parsed.program, null, []);
  const comments = parsed.comments.map((comment) => [at(comment.start), comment.value]);
  return { hits, comments, functions };
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  const input = JSON.parse(readFileSync(0, "utf8"));
  const vite = createRequire(join(input.frontend, "package.json")).resolve("vite");
  const { parseSync } = await import(pathToFileURL(vite).href);
  const out = {};
  for (const { key, path, text } of input.files) out[key] = scan(parseSync, path, text);
  process.stdout.write(JSON.stringify(out));
}
