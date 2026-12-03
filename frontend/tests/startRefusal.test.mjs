// A refused Start offers "Switch it on" only for a station switched off on the page.
import assert from "node:assert/strict";
import { test } from "node:test";
import { switchesOn } from "../src/lib/startRefusal.ts";

const off = { error: "switched off on the page", code: "switched_off" };

test("a start refused because the station is switched off on the page can be switched on", () => {
  assert.equal(switchesOn(off), true);
});

test("anything else is only said", () => {
  const unconfirmed = {
    error: "switched off until you confirm you may receive it under the region chosen",
    code: "unconfirmed",
    confirm: "POST /api/v1/stations/pmr/confirm",
  };
  assert.equal(switchesOn(unconfirmed), false);
  assert.equal(switchesOn({ error: "Receiver A is tuned by hand" }), false);
  assert.equal(switchesOn(null), false);
  assert.equal(switchesOn("switched_off"), false);
});
