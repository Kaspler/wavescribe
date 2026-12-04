// Help reads the shipped guides inside the page: their Markdown, GitHub's anchors, and where each
// link and image leads (a guide in Help, plain text for a doc that isn't shipped, the internet in
// a new tab).
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { headings, inline, parseMarkdown, plainText, slugger } from "../src/help/markdown.ts";
import {
  alignAnchors,
  docHash,
  forStarting,
  guideId,
  helpHash,
  imageSrc,
  linkTarget,
  shortTitle,
} from "../src/help/links.ts";
import { parse } from "../src/lib/router.ts";

test("headings get GitHub's anchors, a repeat numbered", () => {
  const s = slugger();
  assert.equal(s("1. Install"), "1-install");
  assert.equal(s("What Wavescribe keeps…"), "what-wavescribe-keeps");
  assert.equal(s("Connecting it: the SMA trap"), "connecting-it-the-sma-trap");
  assert.equal(s("The law where you are"), "the-law-where-you-are");
  assert.equal(s("min_mentions and `code`"), "min_mentions-and-code");
  assert.equal(s("Ελληνικά — Українська"), "ελληνικά--українська");
  assert.equal(s("Install"), "install");
  assert.equal(s("Install"), "install-1");
  assert.equal(s("Install"), "install-2");
  const doc = parseMarkdown(
    "# Guide\n\n## A `b` **c**\n\ntext\n\n## A b c\n\n```\n## not a heading\n```\n",
  );
  assert.deepEqual(
    headings(doc).map((h) => [h.level, h.text, h.id]),
    [
      [1, "Guide", "guide"],
      [2, "A b c", "a-b-c"],
      [2, "A b c", "a-b-c-1"],
    ],
  );
});

test("blocks: paragraphs, fenced code, lists with their own blocks, quotes, tables, rules", () => {
  const doc = parseMarkdown(
    [
      "Para one",
      "goes on.",
      "",
      "```sh",
      "uv sync   # here",
      "```",
      "",
      "1. **Install**",
      "",
      "   ```sh",
      "   brew install ffmpeg",
      "   ```",
      "",
      "   More text.",
      "",
      "2. Second",
      "",
      "- a",
      "- b",
      "  - nested",
      "- c",
      "",
      "> **Note.** quoted",
      "lazy line",
      "",
      "| Name | Size |",
      "|:--|--:|",
      "| one | 1 |",
      "| two \\| pipe |",
      "",
      "---",
      "",
      "Title",
      "=====",
    ].join("\n"),
  );
  assert.deepEqual(
    doc.map((b) => b.t),
    ["p", "code", "list", "list", "quote", "table", "hr", "h"],
  );
  assert.deepEqual(doc[0], { t: "p", c: [{ t: "text", v: "Para one goes on." }] });
  assert.deepEqual(doc[1], { t: "code", lang: "sh", v: "uv sync   # here" });
  const steps = doc[2];
  assert.equal(steps.ordered, true);
  assert.equal(steps.loose, true);
  assert.deepEqual(
    steps.items[0].map((b) => b.t),
    ["p", "code", "p"],
  );
  assert.equal(steps.items[0][1].v, "brew install ffmpeg");
  const bullets = doc[3];
  assert.equal(bullets.loose, false);
  assert.equal(bullets.items.length, 3);
  assert.deepEqual(
    bullets.items[1].map((b) => b.t),
    ["p", "list"],
  );
  assert.equal(plainText(doc[4].c[0].c), "Note. quoted lazy line");
  const table = doc[5];
  assert.deepEqual(table.align, ["left", "right"]);
  assert.deepEqual(
    table.rows.map((r) => r.map(plainText)),
    [
      ["one", "1"],
      ["two | pipe", ""],
    ],
  );
  assert.deepEqual(doc[7].level, 1);
});

test("an ordered list starts where it says, and a numbered line inside a paragraph is text", () => {
  const doc = parseMarkdown("3. three\n4. four\n\nIn 2026\n2. this stays text");
  assert.equal(doc[0].start, 3);
  assert.equal(doc[1].t, "p");
});

test("a block that is only an HTML comment isn't shown; other raw HTML stays text", () => {
  const doc = parseMarkdown(
    "Before\n\n<!-- tools:start -->\n\nTools\n\n  <!-- one\n  note over lines -->\n\n<!-- tools:end -->\n\nAfter",
  );
  assert.deepEqual(
    doc.map((b) => [b.t, plainText(b.c)]),
    [
      ["p", "Before"],
      ["p", "Tools"],
      ["p", "After"],
    ],
  );
  // in a paragraph, followed by text, or never closed: shown as it is written
  const kept = (md) => plainText(parseMarkdown(md)[0].c);
  assert.equal(kept("Say <!-- this --> here"), "Say <!-- this --> here");
  assert.equal(kept("<!-- a --> and more"), "<!-- a --> and more");
  assert.equal(kept("<!-- never closed"), "<!-- never closed");
});

test("inlines: emphasis, code, links, images, breaks, entities, escapes", () => {
  assert.deepEqual(inline("**bold** and *em* and _em_ and snake_case_word"), [
    { t: "strong", c: [{ t: "text", v: "bold" }] },
    { t: "text", v: " and " },
    { t: "em", c: [{ t: "text", v: "em" }] },
    { t: "text", v: " and " },
    { t: "em", c: [{ t: "text", v: "em" }] },
    { t: "text", v: " and snake_case_word" },
  ]);
  assert.deepEqual(inline("`a **b**` and `` x`y ``"), [
    { t: "code", v: "a **b**" },
    { t: "text", v: " and " },
    { t: "code", v: "x`y" },
  ]);
  assert.deepEqual(inline('[the *guide*](RADIO.md#tuners-and-antennas "T")'), [
    {
      t: "link",
      href: "RADIO.md#tuners-and-antennas",
      title: "T",
      c: [
        { t: "text", v: "the " },
        { t: "em", c: [{ t: "text", v: "guide" }] },
      ],
    },
  ]);
  assert.deepEqual(inline("![a dongle](img/dongle.png)"), [
    { t: "img", src: "img/dongle.png", alt: "a dongle" },
  ]);
  assert.deepEqual(inline("at <http://localhost:8765>."), [
    { t: "text", v: "at " },
    { t: "link", href: "http://localhost:8765", c: [{ t: "text", v: "http://localhost:8765" }] },
    { t: "text", v: "." },
  ]);
  assert.deepEqual(inline("see https://www.radio-browser.info, then"), [
    { t: "text", v: "see " },
    {
      t: "link",
      href: "https://www.radio-browser.info",
      c: [{ t: "text", v: "https://www.radio-browser.info" }],
    },
    { t: "text", v: ", then" },
  ]);
  assert.deepEqual(inline("one  \ntwo\nthree"), [
    { t: "text", v: "one" },
    { t: "br" },
    { t: "text", v: "two three" },
  ]);
  assert.deepEqual(inline("&lt;b&gt; &amp; &#8211; \\*not em\\* ~~gone~~"), [
    { t: "text", v: "<b> & – *not em* " },
    { t: "del", c: [{ t: "text", v: "gone" }] },
  ]);
  // raw HTML is text, never markup
  assert.deepEqual(inline("<script>alert(1)</script>"), [
    { t: "text", v: "<script>alert(1)</script>" },
  ]);
  // brackets that make no link stay as they were written
  assert.deepEqual(inline("[not a link] and *unclosed"), [
    { t: "text", v: "[not a link] and *unclosed" },
  ]);
  assert.deepEqual(inline("***both***"), [
    { t: "em", c: [{ t: "strong", c: [{ t: "text", v: "both" }] }] },
  ]);
});

const GUIDES = [
  {
    id: "getting-started",
    file: "GETTING_STARTED.md",
    title: "Getting started",
    audience: "starting",
    sections: [],
  },
  {
    id: "hardware",
    file: "HARDWARE.md",
    title: "Hardware: what to buy and how to connect it",
    audience: "starting",
    sections: [],
  },
  {
    id: "radio",
    file: "RADIO.md",
    title: "Radio: finding stations",
    audience: "starting",
    sections: [],
  },
  {
    id: "feed",
    file: "FEED.md",
    title: "Wavescribe as a component: the feed",
    audience: "developers",
    sections: [],
  },
  { id: "models", file: "MODELS.md", title: "Models per capability", sections: [] },
];

test("a guide's links: shipped guides in Help, other docs as text, the internet in a new tab", () => {
  assert.deepEqual(linkTarget("RADIO.md#tuners-and-antennas", "hardware", GUIDES), {
    kind: "page",
    hash: "#/help/radio/tuners-and-antennas",
  });
  assert.deepEqual(linkTarget("FEED.md", "radio", GUIDES), { kind: "page", hash: "#/help/feed" });
  assert.deepEqual(linkTarget("./HARDWARE.md#power", "radio", GUIDES), {
    kind: "page",
    hash: "#/help/hardware/power",
  });
  assert.deepEqual(linkTarget("../docs/MODELS.md", "radio", GUIDES), {
    kind: "page",
    hash: "#/help/models",
  });
  assert.deepEqual(linkTarget("#keep-it-running", "getting-started", GUIDES), {
    kind: "page",
    hash: "#/help/getting-started/keep-it-running",
  });
  for (const h of [
    "ARCHITECTURE.md",
    "MEASUREMENTS.md#x",
    "../README.md",
    "../SECURITY.md",
    "../CONTRIBUTING.md",
    "/licenses.txt",
    "javascript:alert(1)",
    "sub/HARDWARE.md",
  ]) {
    assert.deepEqual(linkTarget(h, "radio", GUIDES), { kind: "none" }, h);
  }
  assert.deepEqual(linkTarget("https://brew.sh", "getting-started", GUIDES), {
    kind: "web",
    url: "https://brew.sh",
  });
  assert.deepEqual(linkTarget("mailto:x@example.org", "getting-started", GUIDES), {
    kind: "web",
    url: "mailto:x@example.org",
  });
  assert.deepEqual(linkTarget("http://localhost:8765", "getting-started", GUIDES), {
    kind: "machine",
    url: "http://localhost:8765",
  });
  assert.deepEqual(linkTarget("http://wavescribe.local:8765/#/", "feed", GUIDES), {
    kind: "machine",
    url: "http://wavescribe.local:8765/#/",
  });
});

test("a guide's images come from its own files, never the internet", () => {
  assert.equal(imageSrc("img/dongle.png", "hardware"), "/api/guides/hardware/img/dongle.png");
  assert.equal(imageSrc("./a b.png", "hardware"), "/api/guides/hardware/a%20b.png");
  for (const s of [
    "https://example.org/x.png",
    "//cdn/x.png",
    "/x.png",
    "../x.png",
    "data:image/png;base64,AA",
  ])
    assert.equal(imageSrc(s, "hardware"), null, s);
});

test("the page's links to a guide name its file, and open Help at the guide and section", () => {
  assert.equal(guideId("GETTING_STARTED.md"), "getting-started");
  assert.equal(guideId("AGENT_TOOLS.md"), "agent-tools");
  assert.equal(docHash("HARDWARE.md"), "#/help/hardware");
  assert.equal(docHash("HARDWARE.md#what-to-buy"), "#/help/hardware/what-to-buy");
  assert.equal(docHash("RADIO.md#the-law-where-you-are"), "#/help/radio/the-law-where-you-are");
  assert.equal(helpHash(), "#/help");
  assert.deepEqual(parse(docHash("RADIO.md#the-law-where-you-are")), {
    kind: "help",
    guide: "radio",
    section: "the-law-where-you-are",
  });
  assert.deepEqual(parse(helpHash("hardware", "ελληνικά")), {
    kind: "help",
    guide: "hardware",
    section: "ελληνικά",
  });
});

test("the list: starting-out guides first, developer ones apart, short names", () => {
  assert.deepEqual(
    GUIDES.filter(forStarting).map((g) => g.id),
    ["getting-started", "hardware", "radio", "models"],
  );
  assert.equal(shortTitle(GUIDES[1]), "Hardware");
  assert.equal(shortTitle(GUIDES[0]), "Getting started");
});

test("headings take the server's anchors where the titles agree", () => {
  const heads = [
    { level: 1, text: "Guide", id: "guide" },
    { level: 2, text: "Power", id: "power" },
    { level: 3, text: "Odd one", id: "odd-one" },
    { level: 2, text: "Last", id: "last" },
  ];
  const sections = [
    { anchor: "power", title: "Power", level: 2 },
    { anchor: "last-x", title: "Last", level: 2 },
  ];
  assert.deepEqual(alignAnchors(heads, sections), ["guide", "power", "odd-one", "last-x"]);
});

test("Help opens on what each screen is for: each line opens its guide's section, the guide's top where it lacks it, none where the guide is missing", async () => {
  const { SCREENS, screenLinks } = await import("../src/help/screens.ts");
  const guides = [
    {
      id: "getting-started",
      file: "GETTING_STARTED.md",
      title: "Getting started",
      audience: "starting",
      sections: [
        { anchor: "5-read-along-listen-translate", title: "5", level: 2 },
        { anchor: "7-get-alerts", title: "7", level: 2 },
      ],
    },
  ];
  const { DESCRIBED, SETTINGS_DESCRIBED } = await import("../src/lib/router.ts");
  const got = screenLinks(guides, { screens: DESCRIBED, settings: SETTINGS_DESCRIBED });
  assert.equal(got.find((s) => s.id === "read").at, "5-read-along-listen-translate");
  assert.equal(
    got.find((s) => s.id === "earlier").at,
    undefined,
    "its section missing: the guide's top",
  );
  assert.equal(
    got.some((s) => s.guide === "radio"),
    false,
    "no radio guide here: its screen is left out",
  );
  assert.ok(SCREENS.length <= 8, "a short list");
  for (const s of SCREENS) assert.ok(s.words.length < 100, `${s.name}: one short line`);
  for (const s of SCREENS) {
    const doc = s.doc.startsWith("settings:")
      ? SETTINGS_DESCRIBED[s.doc.slice(9)]
      : DESCRIBED[s.doc];
    assert.ok(doc, `${s.name}: from the router's one map of guide sections`);
  }
  const help = readFileSync(new URL("../src/help/Help.tsx", import.meta.url), "utf8");
  assert.match(help, /const shown = guide;/, "#/help alone doesn't open a guide");
  assert.match(help, /!guide \? \(\s*<Screens guides=\{guides\} \/>/);
});
