// SPDX-License-Identifier: Apache-2.0
// The page flows, the browser half: drives the built page a fixture serves, step by step, in a
// headless browser, and writes what each step reached, with the page's console errors and its
// failed requests, to <out>/<flow>.json and a screenshot of each step to <out>/shots/.
// tests/page_flows.py starts the fixture and runs this; on its own:
//
//   node frontend/flows/flows.mjs --flow page|story --url http://127.0.0.1:<port>/ --out <dir> \
//     [--expect <story's expectations as JSON>]
//
// Nothing plays: the browser runs with --mute-audio, the page's volume is 0, every AudioContext
// the page makes goes through a zero gain, every media element is muted, and no step presses
// Hear it, an alert sound's Try, or a find's row (Enter on a row hears it). What the page tried
// to play is counted all the same. A request or a WebSocket to any host but 127.0.0.1, localhost
// or [::1] is refused and counted as a failed request.

import fs from "node:fs";
import path from "node:path";
import { chromium } from "playwright-core";

const args = {};
for (let i = 2; i < process.argv.length; i += 2) {
  args[process.argv[i].replace(/^--/, "")] = process.argv[i + 1];
}
const FLOW = args.flow;
const URL = args.url.replace(/\/?$/, "/");
const OUT = args.out;
const EXPECT = args.expect ? JSON.parse(fs.readFileSync(args.expect, "utf-8")) : {};
const LOCAL_HOSTS = new Set(["127.0.0.1", "localhost", "[::1]"]);
fs.mkdirSync(path.join(OUT, "shots"), { recursive: true });

const steps = [];
let cur = null;
const note = (s) => {
  cur.detail.push(s);
  console.log(`  - ${s}`);
};

async function main() {
  const browser = await chromium.launch({
    headless: true,
    args: ["--mute-audio", "--autoplay-policy=user-gesture-required"],
  });
  const ctx = await browser.newContext({ viewport: { width: 1440, height: 900 }, locale: "en-GB" });
  await ctx.addInitScript(() => {
    try {
      localStorage.setItem("ws-listen-volume", "0");
    } catch {
      // storage refused: the zero gain below still holds
    }
    window.__flowSound = { contexts: 0, plays: 0 };
    const Real = window.AudioContext;
    if (Real) {
      class Muted extends Real {
        constructor(...a) {
          super(...a);
          window.__flowSound.contexts++;
          this.__mute = super.createGain();
          this.__mute.gain.value = 0;
          this.__mute.connect(super.destination);
        }
        get destination() {
          return this.__mute;
        }
      }
      window.AudioContext = Muted;
      window.webkitAudioContext = Muted;
    }
    const play = HTMLMediaElement.prototype.play;
    HTMLMediaElement.prototype.play = function () {
      window.__flowSound.plays++;
      this.muted = true;
      this.volume = 0;
      return play.call(this);
    };
  });
  // Off this machine: any host but these exactly, so localhost.example.com is refused too.
  const offMachine = (url) =>
    /^(https?|wss?):$/.test(url.protocol) && !LOCAL_HOSTS.has(url.hostname);
  await ctx.route(offMachine, (route) => {
    if (cur) cur.failed.push(`refused, off this machine: ${route.request().url()}`);
    route.abort();
  });
  await ctx.routeWebSocket(offMachine, (ws) => {
    if (cur) cur.failed.push(`refused, off this machine: ${ws.url()}`);
    ws.close({ code: 1008, reason: "off this machine" });
  });
  const page = await ctx.newPage();
  page.on("console", (m) => {
    if (m.type() === "error" && cur) cur.console.push(m.text().slice(0, 400));
  });
  page.on("pageerror", (e) => cur && cur.console.push(`pageerror: ${String(e).slice(0, 400)}`));
  page.on("requestfailed", (r) => {
    const why = r.failure()?.errorText || "";
    // A live stream or a read cut short by the next step's navigation is no failure of the page.
    const live = /\/(api\/events|feed\/v1\/events|api\/.*stream|api\/audio|api\/.*live)/;
    if (why === "net::ERR_ABORTED" && live.test(r.url())) return;
    // A question's answer stream: while the flows intercept requests (the route above), the
    // browser can call it aborted at its end, though the page has read it whole and its end is
    // well formed (a plain client reads it to its end, and so does the browser with no route). The
    // ask step checks the answer itself. Only this request, only that error, is let through.
    const answer = /\/api\/(v1\/)?ask(\?|$)/;
    if (why === "net::ERR_ABORTED" && r.method() === "POST" && answer.test(r.url())) return;
    if (cur) cur.failed.push(`${r.method()} ${r.url().replace(URL, "/")} ${why}`);
  });
  page.on("response", (r) => {
    if (r.status() >= 400 && cur) {
      cur.http.push(`${r.status()} ${r.request().method()} ${r.url().replace(URL, "/")}`);
    }
  });

  const shot = async (name) => {
    const p = path.join(OUT, "shots", `${FLOW}-${name}.png`);
    await page.screenshot({ path: p }).catch(() => {});
    cur.shot = path.relative(OUT, p);
  };
  const go = async (hash, settle = 2000) => {
    await page.goto(URL + hash, { waitUntil: "domcontentloaded" });
    await page.waitForTimeout(settle);
  };
  const visible = async (text, timeout = 8000) => {
    try {
      await page.getByText(text, { exact: false }).first().waitFor({ state: "visible", timeout });
      return true;
    } catch {
      return false;
    }
  };
  const mainText = () =>
    page.evaluate(() => (document.querySelector("main") || document.body).innerText);
  const dismissNotes = async () => {
    // A screen's "About this screen" note: Not now closes it for this visit.
    for (let i = 0; i < 3; i++) {
      const b = page.getByRole("button", { name: "Not now", exact: true });
      if (!(await b.count()) || !(await b.first().isVisible())) break;
      await b
        .first()
        .click()
        .catch(() => {});
      await page.waitForTimeout(300);
    }
  };
  const journeySteps = () =>
    page.$$eval("header ol li button", (b) =>
      b.map((x) => x.innerText.replace(/\s+/g, " ").trim()),
    );
  const stations = () =>
    page.evaluate(async () => {
      const r = await fetch("/api/state", { headers: { "X-Wavescribe": "1" } });
      return (await r.json()).stations;
    });
  const step = async (id, name, fn) => {
    cur = { id, name, reached: false, detail: [], console: [], failed: [], http: [], shot: null };
    steps.push(cur);
    console.log(`[${FLOW}] ${id}: ${name}`);
    try {
      await fn();
      cur.reached = true;
    } catch (e) {
      note(`stopped: ${String(e).split("\n")[0].slice(0, 300)}`);
    }
    await shot(id);
  };

  if (FLOW === "page") {
    await step("first-run", "the terms, then the first run to Ready", async () => {
      await go("");
      if (!(await visible("Before you start"))) throw new Error("the terms didn't show");
      await page.getByLabel("I have read the terms of use and I accept them.").check();
      await page.getByRole("button", { name: "Accept and continue" }).click();
      await page.waitForTimeout(2500);
      if (/I have read the terms of use and I accept them/.test(await mainText())) {
        throw new Error("still on the terms after Accept and continue");
      }
      note(`terms accepted; the page went on to ${await page.evaluate(() => location.hash)}`);
      // The fixture's home has stations, so the page opens Read: the first run is opened as
      // Settings → About opens it.
      await go("#/start");
      if (!(await visible("What do you want to listen to?"))) {
        note("the first page's question (What do you want to listen to?) didn't show");
      }
      for (let i = 0; i < 8; i++) {
        if (await page.getByRole("button", { name: /^Finish:/ }).count()) break;
        const skip = page.getByRole("button", { name: "Skip this step", exact: true });
        if (!(await skip.count())) throw new Error("neither Skip this step nor Finish on a page");
        await skip.first().click();
        await page.waitForTimeout(1500);
      }
      const finish = page.getByRole("button", { name: /^Finish:/ });
      if (!(await finish.count())) throw new Error("Ready (Finish) not reached");
      const names = await journeySteps();
      note(`Ready reached; the steps: ${names.join(" · ")}`);
      // Every step the Ready page sends the person back to is one the first run shows.
      const body = await mainText();
      const missing = [...body.matchAll(/Go back to ([A-Z][\w ]*?)(?= to |[.,;:]|$)/gm)]
        .map((m) => m[1])
        .filter((target) => !names.some((n) => n.includes(target)));
      await shot("first-run-ready");
      if (missing.length) {
        throw new Error(`Ready says "Go back to ${missing.join(", ")}", a step not shown`);
      }
      const label = (await finish.first().innerText()).trim();
      await finish.first().click();
      await page.waitForTimeout(2000);
      note(`${label} → ${await page.evaluate(() => location.hash || "#/")}`);
    });

    await step("models", "Settings: the models list", async () => {
      await go("#/settings/languages");
      await dismissNotes();
      const rows = await page.$$eval("table tr", (r) =>
        r.map((x) => x.innerText.replace(/\s+/g, " ").trim()).filter(Boolean),
      );
      note(`models: ${rows.slice(0, 4).join(" | ")}`);
      if (!(await visible("Recommended models")) || !(await visible("Silero VAD"))) {
        throw new Error("the models list (Recommended models, Silero VAD) didn't show");
      }
    });

    await step("word-rule", "Settings: a word rule made, saved and listed again", async () => {
      await go("#/settings/alerts");
      await dismissNotes();
      await page.getByRole("button", { name: "Words to listen for", exact: true }).click();
      await page.locator("#ru-t-es").fill("puente cerrado");
      await page.getByRole("button", { name: "Save rule", exact: true }).click();
      await page.waitForTimeout(2000);
      await go("#/settings/alerts");
      const text = await page.evaluate(() => document.body.innerText);
      if (!/puente-cerrado/.test(text) || !/puente cerrado/.test(text)) {
        throw new Error("the saved rule puente-cerrado isn't listed after a reload");
      }
      note("rule puente-cerrado (Spanish: puente cerrado) listed after a reload");
    });

    await step("alerts", "Settings: the alert rules, and a sentence tried on them", async () => {
      await go("#/settings/alerts");
      await dismissNotes();
      const text = await page.evaluate(() => document.body.innerText);
      if (!text.includes("civil-protection") || !text.includes("What happens on an alert")) {
        throw new Error("the alert rules or what happens on an alert didn't show");
      }
      // Try a sentence shows the word rules it matches, raising and playing nothing. Its Try is
      // the one in its own section: the alert sound's Try plays.
      const box = page.locator("section", { has: page.locator("h3#al-try") });
      await box.getByLabel("Sentence to try").fill("Hoy el puente cerrado por obras");
      await box.getByRole("button", { name: "Try", exact: true }).click();
      await page.waitForTimeout(2000);
      const said = (await box.innerText()).replace(/\s+/g, " ");
      note(`'Hoy el puente cerrado por obras': ${said.slice(-120)}`);
      if (!/puente-cerrado/.test(said)) {
        throw new Error("the new word rule doesn't match a sentence that says its words");
      }
    });

    await step("receivers", "Radio: the three receivers listed", async () => {
      await go("#/radio", 3000);
      await dismissNotes();
      const found = [];
      for (const r of ["A", "B", "C"]) {
        const b = page.getByRole("button", { name: `What Receiver ${r} can do` });
        if (await b.count()) found.push(r);
      }
      note(`receivers listed: ${found.join(", ") || "none"}`);
      if (found.length !== 3) throw new Error("not all three receivers (A, B, C) are listed");
    });

    await step("look", "Radio: a look around, and what it found", async () => {
      await go("#/radio/look");
      await dismissNotes();
      const box = page
        .locator("label.rd-la-gl", { hasText: "Radio stations" })
        .locator("input[type=checkbox]");
      if (!(await box.isChecked())) await box.check();
      await page.locator(".rd-la-go").getByRole("button", { name: "Look around for me" }).click();
      await page.waitForTimeout(2500);
      if (!(await visible("Looking around", 10000))) throw new Error("no 'Looking around'");
      const t0 = Date.now();
      while (Date.now() - t0 < 180000) {
        if (!(await page.getByText("Looking around with", { exact: false }).count())) break;
        await page.waitForTimeout(3000);
      }
      note(`the look ended after ${Math.round((Date.now() - t0) / 1000)} s`);
      await page.locator("button.rd-blab", { hasText: "FM radio" }).first().click();
      await page.waitForTimeout(1500);
      const rows = await page.$$eval(".rd-ent-row", (r) =>
        r.map((x) => x.innerText.replace(/\s+/g, " ").trim()),
      );
      note(`FM finds: ${rows.length}: ${rows.slice(0, 5).join(" | ")}`);
      if (!rows.length) throw new Error("no finds shown after the look");
    });

    await step("hear-controls", "Radio: each find's Hear it is there (not pressed)", async () => {
      const hear = page.locator(".rd-ent-row").getByRole("button", { name: /^Hear/ });
      const n = await hear.count();
      note(`Hear it on the finds: ${n}`);
      if (!n || !(await hear.first().isVisible())) throw new Error("no Hear it on the finds");
    });

    await step("add-station", "Radio: a station made from a find, sound only", async () => {
      const before = (await stations()).map((s) => s.id);
      let add = page.getByRole("button", { name: "Add RIVER as a station…" });
      if (!(await add.count())) add = page.locator(".rd-ent-row [data-menu='Add as a station…']");
      const label = await add.first().getAttribute("aria-label");
      await add.first().click();
      const dialog = page.locator("dialog[open]");
      await dialog.waitFor({ state: "visible", timeout: 8000 });
      // Sound only needs no model, so nothing is offered for download.
      await dialog.getByRole("button", { name: "Sound only", exact: true }).click();
      await page.waitForTimeout(500);
      note(`${label}: "${(await dialog.innerText()).replace(/\s+/g, " ").slice(0, 120)}…"`);
      await dialog.getByRole("button", { name: "Add as a station", exact: true }).click();
      await page.waitForTimeout(2500);
      const added = (await stations()).filter((s) => !before.includes(s.id));
      note(`new stations: ${added.map((s) => `${s.id} (running ${s.running})`).join(", ")}`);
      if (await page.locator("dialog[open]").count()) throw new Error("the dialog stayed open");
      if (!added.length) throw new Error("no new station after Add as a station");
    });

    await step("feed", "the feed (/feed/v1) in the browser", async () => {
      const got = [];
      for (const p of ["node", "stations", "alerts", "utterances?limit=5"]) {
        const resp = await page.goto(URL + "feed/v1/" + p);
        let shape = "not JSON";
        try {
          const j = JSON.parse(await resp.text());
          shape = Array.isArray(j) ? `a list of ${j.length}` : "an object";
        } catch {
          // shown as not JSON
        }
        got.push([p, resp.status(), shape]);
      }
      note(got.map(([p, s, shape]) => `/feed/v1/${p}: ${s}, ${shape}`).join("; "));
      if (got.some(([, s, shape]) => s !== 200 || shape === "not JSON")) {
        throw new Error("a feed route didn't answer 200 with JSON");
      }
    });
  }

  if (FLOW === "story") {
    await step("reading", "the reading view: the story's lines, translated", async () => {
      await go("", 3000);
      await dismissNotes();
      const text = (await page.evaluate(() => document.body.innerText)).replace(/\s+/g, " ");
      const seen = EXPECT.translations.filter((t) => text.includes(t));
      note(`translations seen: ${seen.length} of ${EXPECT.translations.length}`);
      if (!seen.length) throw new Error("no line of the story in the reading view, translated");
    });

    await step("search", "search finds the line that says a word", async () => {
      await go("", 1500);
      const box = page.getByPlaceholder("Search or ask…");
      await box.fill(EXPECT.search.word);
      await box.press("Enter");
      await page.waitForTimeout(2500);
      const hit = (await mainText()).replace(/\s+/g, " ").includes(EXPECT.search.line);
      note(`'${EXPECT.search.word}' → ${await page.evaluate(() => location.hash)}: ${hit}`);
      if (!hit) throw new Error(`search didn't show "${EXPECT.search.line}"`);
    });

    await step("ask", "a question answered", async () => {
      await go("#/ask", 2000);
      await dismissNotes();
      await page.getByLabel("Your question").fill(EXPECT.ask.question);
      await page.locator("form button[type=submit]").first().click();
      if (!(await visible(EXPECT.ask.answer, 60000))) {
        throw new Error(`the answer "${EXPECT.ask.answer}" didn't appear`);
      }
      note(`answered: ${EXPECT.ask.answer}`);
    });
  }

  const sound = await page.evaluate(() => window.__flowSound).catch(() => null);
  await browser.close();
  const result = { flow: FLOW, url: URL, sound, steps };
  fs.writeFileSync(path.join(OUT, `${FLOW}.json`), JSON.stringify(result, null, 1));
}

main().catch((e) => {
  console.error(e);
  const result = { flow: FLOW, crashed: String(e), steps };
  fs.writeFileSync(path.join(OUT, `${FLOW}.json`), JSON.stringify(result, null, 1));
  process.exit(2);
});
