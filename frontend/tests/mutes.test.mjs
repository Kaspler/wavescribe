// Muting a rule: the words for it, when "tomorrow morning" ends, and the page's own count to the
// end of a mute (no event says when one ends), after which it asks for the rules again.
import assert from "node:assert/strict";
import { mock, test } from "node:test";
import {
  MUTE_CHOICES,
  MUTE_SAYS,
  canMute,
  choiceLine,
  isMuted,
  muteEnd,
  mutedWords,
  nextMorning,
  nextMuteEnd,
  whenMuteEnds,
} from "../src/lib/mutes.ts";

const clock = (t) => {
  const d = new Date(t * 1000);
  return `${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`;
};
/** Epoch seconds of a local time. */
const local = (y, mo, d, h, mi = 0) => new Date(y, mo - 1, d, h, mi).getTime() / 1000;

test("the menu's three ways, in its words, and what muting does", () => {
  assert.deepEqual(
    MUTE_CHOICES.map((c) => c.title),
    ["Mute for an hour", "Mute until tomorrow morning", "Mute until I switch it back on"],
  );
  assert.deepEqual(
    MUTE_CHOICES.map((c) => c.value),
    ["hour", "tomorrow", "until_unmuted"],
  );
  assert.match(MUTE_SAYS, /still written down and listed as muted/);
  assert.match(MUTE_SAYS, /Nothing is announced or sent/);
});

test("tomorrow morning is the next 07:00 on this clock: later today before 07:00, else the next day", () => {
  assert.equal(nextMorning(local(2026, 3, 10, 1, 30)), local(2026, 3, 10, 7));
  assert.equal(nextMorning(local(2026, 3, 10, 7, 0)), local(2026, 3, 11, 7));
  assert.equal(nextMorning(local(2026, 3, 10, 22, 15)), local(2026, 3, 11, 7));
  assert.equal(nextMorning(local(2026, 12, 31, 23, 59)), local(2027, 1, 1, 7));
  assert.equal(
    clock(nextMorning(local(2026, 10, 24, 20))),
    "07:00",
    "07:00 across a clock change too",
  );
});

test("each way ends when the server's would, and says so under it", () => {
  const now = local(2026, 3, 10, 14, 20);
  assert.equal(muteEnd("hour", now), now + 3600);
  assert.equal(muteEnd("tomorrow", now), local(2026, 3, 11, 7));
  assert.equal(muteEnd("until_unmuted", now), null);
  assert.equal(choiceLine("hour", now, clock), "Until 15:20");
  assert.equal(choiceLine("tomorrow", now, clock), "Until 07:00");
  assert.equal(choiceLine("until_unmuted", now, clock), null);
});

test("a muted rule in words: until when, or until switched back on", () => {
  assert.equal(mutedWords(local(2026, 3, 11, 7), clock), "Muted until 07:00");
  assert.equal(mutedWords(null, clock), "Muted");
  assert.equal(mutedWords(undefined, clock), "Muted");
});

test("a mute whose time has passed is over, before the page asks again; a server without muting offers none", () => {
  const now = 1_000_000;
  assert.equal(isMuted({ muted: true, muted_until: now + 1 }, now), true);
  assert.equal(isMuted({ muted: true, muted_until: now }, now), false);
  assert.equal(isMuted({ muted: true, muted_until: null }, now), true);
  assert.equal(isMuted({ muted: false, muted_until: null }, now), false);
  assert.equal(isMuted({}, now), false);
  assert.equal(canMute({ muted: false }), true);
  assert.equal(canMute({ id: "old-server" }), false);
});

test("the soonest end ahead is the one waited for; one until switched back on, or past, isn't", () => {
  const now = 5000;
  const rules = [
    { id: "a", muted: true, muted_until: now + 3600 },
    { id: "b", muted: true, muted_until: now + 60 },
    { id: "c", muted: true, muted_until: null },
    { id: "d", muted: true, muted_until: now - 10 },
    { id: "e", muted: false, muted_until: now + 5 },
  ];
  assert.equal(nextMuteEnd(rules, now), now + 60);
  assert.equal(nextMuteEnd([rules[2], rules[3]], now), null);
  assert.equal(nextMuteEnd(null, now), null);
});

test("the page asks again a second after a mute ends, once, and not at all once cancelled", (t) => {
  t.mock.timers.enable({ apis: ["setTimeout", "Date"], now: 1_000_000_000 });
  const now = () => Date.now();
  const end = 1_000_000 + 3600; // seconds: an hour from now
  let asked = 0;
  const stop = whenMuteEnds(
    [
      { id: "road", muted: true, muted_until: end },
      { id: "fire", muted: true, muted_until: null },
    ],
    () => asked++,
    now,
    globalThis,
  );
  t.mock.timers.tick(3600 * 1000);
  assert.equal(asked, 0, "not at the end itself: the server's clock may not have passed it");
  t.mock.timers.tick(1000);
  assert.equal(asked, 1);
  t.mock.timers.tick(24 * 3600 * 1000);
  assert.equal(asked, 1, "once");
  stop();

  let again = 0;
  const cancel = whenMuteEnds(
    [{ id: "road", muted: true, muted_until: 1_000_000 + 7200 + 3600 }],
    () => again++,
    now,
    globalThis,
  );
  cancel();
  t.mock.timers.tick(48 * 3600 * 1000);
  assert.equal(again, 0);
});

test("nothing is waited for when no mute has an end", () => {
  const timers = { setTimeout: mock.fn(), clearTimeout: mock.fn() };
  const stop = whenMuteEnds(
    [
      { id: "x", muted: true, muted_until: null },
      { id: "y", muted: false },
    ],
    () => {},
    () => 0,
    timers,
  );
  stop();
  assert.equal(timers.setTimeout.mock.callCount(), 0);
  assert.equal(timers.clearTimeout.mock.callCount(), 0);
});

test("an end further off than a timer can wait is waited for in steps", () => {
  let t = 0;
  const waits = [];
  const timers = {
    setTimeout: (fn, ms) => {
      waits.push([fn, ms]);
      return waits.length;
    },
    clearTimeout: () => {},
  };
  let asked = 0;
  whenMuteEnds(
    [{ id: "x", muted: true, muted_until: 40 * 86400 }],
    () => asked++,
    () => t,
    timers,
  );
  assert.equal(waits[0][1], 2 ** 31 - 1);
  t += waits[0][1];
  waits[0][0]();
  assert.equal(waits[1][1], 40 * 86400 * 1000 + 1000 - t);
  waits[1][0]();
  assert.equal(asked, 1);
});
