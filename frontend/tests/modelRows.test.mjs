// A model's row under Settings → Languages and models leads with what the model does and its
// size, says whether it fits in plain words, keeps the numbers, the licence and the credits under
// a Details fold that starts closed, and says beside the Download button when a licence needs
// accepting. The Downloads table stacks each download into one block on a phone.
import assert from "node:assert/strict";
import { readFileSync, mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { after, before, test } from "node:test";
import {
  fitWords,
  leadText,
  licenceName,
  licenceNeed,
  memoryText,
  modelName,
} from "../src/lib/models.ts";

const parakeet = {
  id: "parakeet-tdt-0.6b-v3",
  name: "Parakeet TDT 0.6B v3",
  summary: "Writes down speech in 25 European languages",
  capability: "asr",
  backend: "parakeet-mlx",
  tier: "default",
  license: "CC-BY-4.0",
  license_url: "https://creativecommons.org/licenses/by/4.0/",
  languages: ["en", "fr"],
  attribution: "Parakeet-TDT-0.6B-v3 by NVIDIA (CC-BY-4.0); MLX conversion by mlx-community.",
  notes: "",
  tested: "Bake-off: 63× real time",
  origin: "registry",
  upstream: "https://huggingface.co/nvidia/parakeet-tdt-0.6b-v3",
  installed: false,
  size_gb: 2.34,
  removable: true,
  accepted: true,
  in_use: [],
  loaded: false,
  error: null,
  unsafe_targets: [],
  speed: null,
  have_bytes: 0,
  left_bytes: 2_340_000_000,
  cut_bytes: 0,
  free_bytes: 90e9,
  disk: "1",
  fit: {
    level: "good",
    need_gb: 2.8,
    available_gb: 51.8,
    reason: "fits: needs ~2.8 GB; 51.8 GB usable",
  },
};
const gemma = {
  ...parakeet,
  id: "translategemma-4b-it-4bit",
  name: "",
  summary: "",
  capability: "translate",
  backend: "mlx-lm",
  tier: "opt-in",
  accepted: false,
  license: "LicenseRef-Gemma",
  license_url: "https://ai.google.dev/gemma/terms",
  languages: ["*"],
  tested: "",
  origin: "catalog",
  size_gb: 2.6,
  attribution: "",
  upstream: "https://huggingface.co/google/translategemma-4b-it",
};

test("a row leads with what the model does and its size; one without a summary says its languages", () => {
  assert.equal(
    leadText(parakeet, "2 languages"),
    "Writes down speech in 25 European languages · 2.3 GB",
  );
  assert.equal(
    leadText({ ...parakeet, size_gb: 0.0023, summary: "Hears where speech starts and stops" }, ""),
    "Hears where speech starts and stops · 2 MB",
  );
  assert.equal(leadText(gemma, "Any language"), "Any language · 2.6 GB");
  assert.equal(
    leadText({ ...gemma, size_gb: null }, "Any language"),
    "Any language · size unknown",
  );
  assert.equal(modelName(parakeet), "Parakeet TDT 0.6B v3");
  assert.equal(modelName(gemma), "translategemma-4b-it-4bit"); // no name: its id
  assert.equal(modelName(undefined, "gone-model"), "gone-model");
});

test("whether a model fits is said in plain words, and its numbers are kept for Details", () => {
  assert.deepEqual(fitWords("good"), ["Fits this Mac", "good"]);
  assert.deepEqual(fitWords("tight"), ["Fits, but tight with the others", "warn"]);
  assert.deepEqual(fitWords("too_big"), ["Too big for this Mac", "warn"]);
  assert.deepEqual(fitWords("unknown"), ["Size unknown", "muted"]);
  assert.deepEqual(fitWords(undefined), ["Size unknown", "muted"]);
  assert.equal(
    memoryText(parakeet.fit),
    "Needs about 2.8 GB of the 51.8 GB models can use on this Mac",
  );
  assert.equal(
    memoryText({ need_gb: null, available_gb: 51.8 }),
    "Size unknown until it's downloaded or looked up",
  );
});

test("a licence with terms is said before a download, accepted or not; a permissive one isn't", () => {
  assert.deepEqual(licenceNeed(gemma), ["Needs you to accept its licence", ""]);
  assert.deepEqual(licenceNeed({ ...gemma, tier: "restricted" }), [
    "Needs you to accept its licence",
    ", for non-commercial use only",
  ]);
  assert.deepEqual(licenceNeed({ ...gemma, accepted: true }), ["You accepted its licence", ""]);
  assert.equal(licenceNeed({ ...gemma, installed: true }), null);
  assert.equal(licenceNeed(parakeet), null);
  assert.equal(licenceName("LicenseRef-Gemma"), "Gemma");
  assert.equal(licenceName("CC-BY-4.0"), "CC-BY-4.0");
});

// -- the rows as React draws them -------------------------------------------------------------

let vite, cache, render, Models, h;
before(async () => {
  const { createServer } = await import("vite");
  cache = mkdtempSync(join(tmpdir(), "wavescribe-vite-"));
  vite = await createServer({
    root: new URL("..", import.meta.url).pathname,
    configFile: false,
    logLevel: "error",
    cacheDir: cache,
    appType: "custom",
    server: { middlewareMode: true, hmr: false, ws: false },
    optimizeDeps: { noDiscovery: true, include: [] },
  });
  Models = await vite.ssrLoadModule("/src/manage/Models.tsx");
  ({ renderToStaticMarkup: render } = await import("react-dom/server"));
  ({ createElement: h } = await import("react"));
});
after(async () => {
  await vite?.close();
  if (cache) rmSync(cache, { recursive: true, force: true });
});

const row = (e, job) =>
  render(
    h(Models.ModelRow, {
      e,
      job,
      chain: [e.id],
      move: () => undefined,
      setChain: async () => {},
      reload: async () => {},
    }),
  );
const text = (html) => html.replace(/<[^>]+>/g, " ").replace(/\s+/g, " ");

test("a row: its name, the lead line with the size, the fit in words; the id only under Details", () => {
  const html = row(parakeet);
  const details = html.indexOf("<details");
  assert.ok(details > 0);
  const [head, folded] = [text(html.slice(0, details)), text(html.slice(details))];
  assert.match(head, /Parakeet TDT 0\.6B v3/);
  assert.match(head, /Writes down speech in 25 European languages · 2\.3 GB/);
  assert.match(head, /Fits this Mac/);
  assert.match(head, /Download · 2\.3 GB/);
  for (const lab of [
    "parakeet-tdt-0.6b-v3",
    "Bake-off",
    "CC-BY-4.0",
    "permissive",
    "MLX conversion",
    "needs ~",
    "parakeet-mlx",
  ]) {
    assert.ok(!head.includes(lab), `${lab} stays under Details`);
  }
  assert.match(folded, /parakeet-tdt-0\.6b-v3/);
});

test("Details starts closed and holds the numbers, the licence with its tier, the credits and the source", () => {
  const html = row(parakeet);
  const fold = html.slice(html.indexOf("<details"), html.indexOf("</details>"));
  assert.match(fold, /^<details class="fold m-details">/); // no `open`: closed until asked
  assert.match(fold, /<summary>.*Details<\/summary>/);
  const said = text(fold);
  assert.match(said, /Tested Bake-off: 63× real time/);
  assert.match(said, /Needs about 2\.8 GB of the 51\.8 GB models can use on this Mac/);
  assert.match(said, /90\.0 GB free on this disk/);
  assert.match(
    fold,
    /<a href="https:\/\/creativecommons\.org\/licenses\/by\/4\.0\/"[^>]*>CC-BY-4\.0<\/a>: a permissive licence/,
  );
  assert.match(said, /MLX conversion by mlx-community/);
  assert.match(fold, /href="https:\/\/huggingface\.co\/nvidia\/parakeet-tdt-0\.6b-v3"/);
});

test("a licence to accept is said next to the button, outside Details, with its link", () => {
  const html = row(gemma);
  const head = html.slice(0, html.indexOf("<details"));
  assert.match(text(head), /Accept the licence…/);
  assert.match(
    head,
    /<p class="m-licence-need">Needs you to accept its licence \(<a href="https:\/\/ai\.google\.dev\/gemma\/terms"[^>]*>Gemma<\/a>\)<\/p>/,
  );
  assert.match(text(head), /translategemma-4b-it-4bit/); // no name: the id is its title
  assert.ok(!row(parakeet).includes("m-licence-need"));
});

test("the plain fit words show on the row, tight and too big alike", () => {
  assert.match(
    text(row({ ...parakeet, fit: { ...parakeet.fit, level: "tight" } })),
    /Fits, but tight with the others/,
  );
  assert.match(
    text(row({ ...parakeet, fit: { ...parakeet.fit, level: "too_big" } })),
    /Too big for this Mac/,
  );
});

test("downloads: one block each on a phone, named by the model's name, state and progress under it", () => {
  const d = {
    "parakeet-tdt-0.6b-v3": {
      model: "parakeet-tdt-0.6b-v3",
      state: "running",
      bytes: 1.2e9,
      total_bytes: 2.34e9,
      percent: 51,
      speed: 12e6,
      eta_s: 95,
    },
    yamnet: { model: "yamnet", state: "failed", error: "couldn't download yamnet: no connection" },
  };
  const html = render(h(Models.Downloads, { d, models: [parakeet], reload: async () => {} }));
  assert.match(html, /^<section[^>]*>.*<div class="m-dl-table"><div class="table-wrap"><table/);
  const rows = html.split("<tr>").slice(2); // the head's row, then one per download
  assert.equal(rows.length, 2);
  assert.match(rows[0], /<td class="m-dl-name">Parakeet TDT 0\.6B v3<\/td><td class="m-dl-state">/);
  assert.match(text(rows[0]), /downloading Stop .*1\.2 of 2\.3 GB/);
  assert.match(rows[0], /aria-label="Parakeet TDT 0\.6B v3 downloaded"/);
  assert.match(rows[1], /<td class="m-dl-name">yamnet<\/td>/); // not in the list: its id
  // On a phone the table's parts are blocks, the head is gone and nothing is squeezed into columns.
  const css = readFileSync(new URL("../src/manage/manage.css", import.meta.url), "utf8");
  const phone = css.slice(css.indexOf("@media (max-width: 719px) {\n  .m-dl-table thead"));
  const block = phone.slice(0, phone.indexOf("\n}\n"));
  assert.match(block, /\.m-dl-table thead \{\s+display: none;\s+\}/);
  assert.match(
    block,
    /\.m-dl-table :is\(table, tbody, tr, td\) \{\s+display: block;\s+width: auto;\s+\}/,
  );
  assert.match(block, /\.manage \.m-dl-table \.m-dl-progress progress \{\s+max-width: none;\s+\}/);
});
