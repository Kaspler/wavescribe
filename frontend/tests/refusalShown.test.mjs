// A refusal the page knows by its code is said in the page's own words, with the server's sentence
// under Details: a person asked first for a kind of radio reads what to do on the page, never the
// call a program makes. Listening for a moment draws the server's words as it goes, and each
// refusal's.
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

test("listening for a moment draws the server's words as it goes, and each refusal's", async () => {
  const { MomentLine } = await page("radio/Moment.tsx");
  const draw = (mo, more = {}) =>
    render(MomentLine, {
      mo: { answer: null, refused: null, asking: false, ...mo },
      ticked: false,
      onTicked() {},
      onAsk() {},
      told: { tell() {}, is: () => false, key: () => "k" },
      ...more,
    });
  const said = (h) => inside(h, "p", "rd-moment-says").map(text);
  const idle = draw({});
  assert.deepEqual(inside(idle, "button").map(text), ["Listen for a moment"]);
  assert.deepEqual(said(idle), []);
  const moment = (state, words, more = {}) => ({
    mhz: 6.1,
    receiver: "a",
    state,
    words,
    speech: null,
    music: null,
    sounds_like: null,
    telling: false,
    offer: null,
    ...more,
  });
  const waiting = "A receiver here listens to it for a moment soon.";
  assert.deepEqual(said(draw({ answer: moment("waiting", waiting) })), [waiting]);
  const heard = "Speech; it sounds like French.";
  assert.deepEqual(said(draw({ answer: moment("heard", heard, { speech: true }) })), [heard]);
  // a refusal: the server's sentence and its way out, as it is
  const no = (code, words, more = {}) => ({
    text: words,
    code,
    stops: [],
    slice: null,
    privacy: null,
    says: null,
    gainDb: null,
    gainStations: null,
    ...more,
  });
  for (const [code, words] of [
    ["paused", "Listening is paused: resume it, then ask again."],
    ["not_covered", "No receiver takes in 6.1 MHz now, so none can listen to it for a moment."],
    ["not_given", "This token may not be told about this kind of radio."],
  ])
    assert.deepEqual(said(draw({ refused: no(code, words) })), [words], code);
  // a kind not confirmed: the server's sentence to tick, never ticked for the person
  const says = "I may listen to business radio where I am.";
  const asked = draw({ refused: no("acknowledge", "x", { privacy: "utility", says }) });
  const box = elements(asked, "input").find((i) => i.type === "checkbox");
  assert.ok(box && !("checked" in box), "never ticked for them");
  assert.ok(text(asked).includes(says));
  assert.match(
    said(asked)[0],
    /tick the sentence above if it's true for you, then Listen for a moment again/,
  );
});

test("a moment's tick is unticked again after any answer", async () => {
  const { MomentLine } = await page("radio/Moment.tsx");
  const { asked, NONE } = await page("radio/momentAsk.ts");
  const says = "I may listen to business radio where I am.";
  const ack = {
    text: "x",
    code: "acknowledge",
    stops: [],
    slice: null,
    privacy: "utility",
    says,
    gainDb: null,
    gainStations: null,
  };
  const draw = (mo) =>
    render(MomentLine, {
      mo,
      onTicked() {},
      onAsk() {},
      told: { tell() {}, is: () => false, key: () => "k" },
    });
  const box = (h) => elements(h, "input").find((i) => i.type === "checkbox");
  const ticked = { ...NONE, refused: ack, ticked: true };
  assert.ok("checked" in box(draw(ticked)), "ticked by the person");
  // asked again and refused again (the confirmation taken back meanwhile): shown unticked
  const again = asked(ticked, { refused: ack }, 0);
  assert.ok(!("checked" in box(draw(again))), "never ticked from before");
  for (const r of [{ moment: null }, { terms: true }])
    assert.equal(asked(ticked, r, 0).ticked, false);
});

test("a moment no answer comes for stops being asked about, and says so", async () => {
  const { MomentLine } = await page("radio/Moment.tsx");
  const { afterRead, asked, FAILS_MAX, FOLLOW_S, follows, NONE } = await page("radio/momentAsk.ts");
  const waiting = {
    mhz: 6.1,
    receiver: "a",
    state: "waiting",
    words: "Soon.",
    speech: null,
    music: null,
    sounds_like: null,
    telling: false,
    offer: null,
  };
  let s = asked(NONE, { moment: waiting }, 100);
  assert.ok(follows(s));
  // reads that fail in a row: asked again until the last allowed, then it stops
  for (let k = 1; k < FAILS_MAX; k++) {
    s = afterRead(s, undefined, 100 + 2 * k);
    assert.ok(follows(s), `failure ${k}`);
  }
  s = afterRead(s, undefined, 100 + 2 * FAILS_MAX);
  assert.ok(!follows(s));
  const h = render(MomentLine, {
    mo: s,
    onTicked() {},
    onAsk() {},
    told: { tell() {}, is: () => false, key: () => "k" },
  });
  assert.match(text(inside(h, "p", "rd-moment-says")[0]), /stopped asking/);
  // a read that works clears the failures; past the follow time it stops even so
  s = afterRead(asked(NONE, { moment: waiting }, 100), undefined, 102);
  s = afterRead(s, waiting, 104);
  assert.equal(s.fails, 0);
  assert.ok(follows(afterRead(s, waiting, 100 + FOLLOW_S - 1)));
  assert.ok(!follows(afterRead(s, waiting, 100 + FOLLOW_S)));
  // heard: nothing more to ask, and nothing said of stopping
  const heard = afterRead(s, { ...waiting, state: "heard", words: "Speech." }, 110);
  assert.deepEqual([follows(heard), heard.stopped], [false, null]);
});
