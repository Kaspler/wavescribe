// A refusal the page knows by its code is said in the page's own words, with the server's sentence
// under Details: a person asked first for a kind of radio reads what to do on the page, never the
// call a program makes.
import { elements, inside, page, render, text } from "./render.mjs";
import assert from "node:assert/strict";
import { test } from "node:test";

const { refused, shownRefusal } = await page("manage/refusals.ts");
const { Refusal } = await page("manage/Refusal.tsx");

/** The line a person reads, and what Details holds, of `shown` drawn as the panels draw it. */
function drawn(shown) {
  const markup = render(Refusal, shown);
  const [line, details] = inside(markup, "p").map(text);
  return { line, details, folded: elements(markup, "details").length };
}

test("asked first for a kind of radio: the page's own line, the server's under Details", () => {
  const confirm = "POST /api/v1/radio/confirmations/private/listen (an admin token)";
  const server = `Station 'w': 446.00625 MHz is walkie-talkies (Private radio). Confirm you may listen to it where you are (docs/RADIO.md); a program confirms it with ${confirm}.`;
  const data = { code: "acknowledge", kind: "private", act: "listen", privacy: "private", confirm };
  for (const again of ["Start watching", "Add as a station"]) {
    const { line, details, folded } = drawn(shownRefusal(refused(server, data), again));
    assert.equal(
      line,
      `Listening to this kind of radio asks you first: tick the sentence above if it's true for you, then ${again} again.`,
    );
    assert.doesNotMatch(line, /\/api\//);
    assert.deepEqual([details, folded], [server, 1]);
  }
});

test("any other refusal is the server's sentence as it is, with nothing folded", () => {
  for (const data of [{ code: "busy", holders: ["A"] }, { code: "out_of_reach" }, null]) {
    const { line, folded } = drawn(shownRefusal(refused("Receiver B is busy.", data), "Go"));
    assert.deepEqual([line, folded], ["Receiver B is busy.", 0], JSON.stringify(data));
  }
});
