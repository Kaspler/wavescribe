// React calls a component's hooks in the same order on every render: a hook after an early return
// runs on some renders and not others, and React then throws ("Rendered more hooks than during the
// previous render") and the screen goes blank. Settings → Alerts did, through Summaries on a
// schedule, once its schedule had loaded. This reads each component's own statements, the ones
// at the top of its body, and finds a hook called after one that can return.
import assert from "node:assert/strict";
import { readFileSync, readdirSync } from "node:fs";
import { test } from "node:test";

const SRC = new URL("../src/", import.meta.url);

function files(dir) {
  return readdirSync(dir, { withFileTypes: true }).flatMap((e) =>
    e.isDirectory()
      ? files(new URL(`${e.name}/`, dir))
      : e.name.endsWith(".tsx")
        ? [new URL(e.name, dir)]
        : [],
  );
}

/** In `src`, each component (a function whose name starts with a capital, at the start of a
 * line) with a hook called at the top of its body after a statement there that returns: the
 * component, and the line of that hook and of the return before it. */
export function hooksAfterReturn(src) {
  const lines = src.split("\n");
  const found = [];
  for (let i = 0; i < lines.length; i++) {
    const head = lines[i].match(/^(?:export )?function ([A-Z]\w*)\(/);
    if (!head) continue;
    let returned = null;
    for (let j = i + 1; j < lines.length && lines[j] !== "}"; j++) {
      const l = lines[j];
      if (!/^ {2}\S/.test(l)) continue; // the body's own statements, not what is nested in them
      const hook = l.search(/\buse[A-Z]\w*\(/);
      // a hook inside a function made on this line isn't called here
      if (returned != null && hook >= 0 && !/=>|function\b/.test(l.slice(0, hook))) {
        found.push({ component: head[1], hook: j + 1, after: returned + 1 });
      }
      if (/^ {2}return\b/.test(l) || /^ {2}if \(.*\)\s*return\b/.test(l)) returned ??= j;
      else if (/^ {2}if \(.*\{\s*$/.test(l)) {
        for (let k = j + 1; k < lines.length && !/^ {2}\}/.test(lines[k]); k++) {
          if (/^ {4}return\b/.test(lines[k])) {
            returned ??= j;
            break;
          }
        }
      }
    }
  }
  return found;
}

test("the finder sees a hook after an early return, and nothing in a hook-safe component", () => {
  const bad = [
    "export function Late() {",
    "  const a = useLoad(get);",
    "  if (!a) {",
    "    return null;",
    "  }",
    "  const { told } = useNeeds([]);",
    "  return <p />;",
    "}",
  ].join("\n");
  assert.deepEqual(hooksAfterReturn(bad), [{ component: "Late", hook: 6, after: 3 }]);
  const one = [
    "function Short() {",
    "  if (!x) return null;",
    "  useEffect(() => {});",
    "  return null;",
    "}",
  ].join("\n");
  assert.deepEqual(hooksAfterReturn(one), [{ component: "Short", hook: 3, after: 2 }]);
  const good = [
    "export function Fine() {",
    "  const a = useLoad(get);",
    "  const n = useNeeds([]);",
    "  if (!a) return null;",
    "  const f = () => useless(1);",
    "  return <p />;",
    "}",
  ].join("\n");
  assert.deepEqual(hooksAfterReturn(good), []);
});

test("Summaries on a schedule asks for its needs before it can return while loading", () => {
  const src = readFileSync(new URL("manage/SummarySchedule.tsx", SRC), "utf8");
  assert.deepEqual(hooksAfterReturn(src), []);
});

test("no component on the page calls a hook after an early return", () => {
  const late = files(SRC).flatMap((f) =>
    hooksAfterReturn(readFileSync(f, "utf8")).map(
      (x) =>
        `${f.pathname.split("/src/")[1]}:${x.hook} ${x.component} (after the return at ${x.after})`,
    ),
  );
  assert.deepEqual(late, []);
});
