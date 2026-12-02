// A live `rds` event, as the stream brings it, reaches the station's live status, and with it the
// line under its column's name (what is on, a traffic announcement now). Made-up values.
import assert from "node:assert/strict";
import { registerHooks } from "node:module";
import { test } from "node:test";

/** The page's own modules import without extensions, as Vite resolves them. */
registerHooks({
  resolve(spec, ctx, next) {
    try {
      return next(spec, ctx);
    } catch (e) {
      if (spec.startsWith(".") && !/\.[a-z]+$/.test(spec)) return next(`${spec}.ts`, ctx);
      throw e;
    }
  },
});

const { S, takeEvent } = await import("../src/lib/live.ts");
const { on } = await import("../src/lib/store.ts");
const { TRAFFIC_NOW, rdsOf, trafficNow, whatsOn } = await import("../src/lib/rds.ts");

const RDS = {
  pi: "C201",
  ps: "HARBOUR",
  pty: 10,
  pty_name: "Pop music",
  rt: "Made-up radiotext",
  ta: false,
  rt_plus: {},
};
const event = (station, changed) => JSON.stringify({ id: 7, station, time: 1800000000, changed });

test("an rds event changes what the station's column shows, and the column is told", () => {
  S.live = { harbour: { state: "running", rds: RDS }, other: { state: "running", rds: null } };
  let told = 0;
  const stop = on("status", () => told++);
  takeEvent("rds", event("harbour", { rt: "Other made-up text", ta: true }));
  const r = rdsOf(S.live.harbour.rds);
  assert.equal(whatsOn(r), "Other made-up text");
  assert.equal(trafficNow(r), true, TRAFFIC_NOW);
  assert.equal(r.ps, "HARBOUR", "what didn't change stays");
  assert.equal(told, 1);
  // a station that sent nothing before starts with what the change says
  takeEvent("rds", event("other", { pi: "C202", ps: "VALLEY" }));
  assert.equal(rdsOf(S.live.other.rds).ps, "VALLEY");
  assert.equal(told, 2);
  stop();
});

test("a change for a station that isn't running, or a malformed one, changes nothing", () => {
  S.live = { harbour: { state: "running", rds: RDS } };
  let told = 0;
  const stop = on("status", () => told++);
  takeEvent("rds", event("nowhere", { rt: "Made-up" }));
  takeEvent("rds", "{not json");
  takeEvent("rds", JSON.stringify({ changed: { rt: "Made-up" } }));
  assert.deepEqual(Object.keys(S.live), ["harbour"]);
  assert.equal(whatsOn(rdsOf(S.live.harbour.rds)), "Made-up radiotext");
  assert.equal(told, 0);
  stop();
});
