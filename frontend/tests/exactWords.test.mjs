// The words an alert relied on, marked in its quote: the server's spans (a keyword's, or the exact
// words a rule in words gave), counted in code points as the server counts them, never made up
// for a rule in words whose model gave none. Run with `npm --prefix frontend test`.
import assert from "node:assert/strict";
import { test } from "node:test";
import {
  excerptStart,
  markParts,
  mergeSpans,
  noExactWords,
  quoteSpans,
} from "../src/reading/alertText.ts";

/** [start, end) of `word` in `text`, in code points. */
const at = (text, word, from = 0) => {
  const i = text.indexOf(word, from);
  assert.ok(i >= 0, `${word} in the text`);
  const start = Array.from(text.slice(0, i)).length;
  return [start, start + Array.from(word).length];
};
const marked = (text, spans) =>
  markParts(
    text,
    spans.map(([a, b]) => [a, b, "high"]),
  )
    .filter((p) => p.mark)
    .map((p) => p.text);

test("a rule in words marks the model's exact words, counted in code points past an astral character", () => {
  const quote = "🚨🌊 𝐍𝐞𝐰𝐬: residents of the lower town are told to leave their homes before dark.";
  const span = at(quote, "told to leave their homes");
  assert.notEqual(span[0], quote.indexOf("told"), "UTF-16 units and code points differ here");
  const a = { id: 4, kind: "llm", quote, terms: [], spans: [span], exact_words: true };
  assert.deepEqual(quoteSpans(a), [span]);
  assert.deepEqual(marked(quote, quoteSpans(a)), ["told to leave their homes"]);
  assert.equal(noExactWords(a), false);
});

test("in a script written without spaces the words are marked, and a late match is opened a little before it", () => {
  const quote =
    "今天是星期四，天气晴朗，气温在二十度左右，交通状况良好，市中心的商店照常营业，公园里有很多散步的市民，" +
    "下午有一场音乐会，晚上的新闻节目会准时播出，图书馆和博物馆今天都开放到晚上八点，地铁和公交车按平常的时间表运行，" +
    "根据最新通知，河流沿岸的居民必须立即撤离到高处避难，请大家注意安全。";
  const span = at(quote, "立即撤离到高处避难");
  assert.ok(span[0] > 90, "the match comes late");
  const a = { kind: "llm", quote, spans: [span], exact_words: true };
  const spans = quoteSpans(a);
  assert.deepEqual(marked(quote, spans), ["立即撤离到高处避难"]);
  // No space to start a word at: it opens a little before the match, not at the match itself;
  // each of these characters is drawn about twice as wide as a letter, so 20 of them.
  assert.equal(excerptStart(quote, spans), span[0] - 20);
  // Wide characters fill the folded lines sooner: a match 50 characters in is opened at too.
  const short = Array.from(quote)
    .slice(span[0] - 50)
    .join("");
  assert.equal(excerptStart(short, [[50, 59]]), 30);
  // The same count of Latin letters keeps the opening.
  assert.equal(excerptStart("a".repeat(50) + " flood", [[51, 56]]), 0);
});

test("a rule in words whose model gave no exact words marks nothing and says so", () => {
  const a = {
    kind: "llm",
    quote: "The river is rising fast near the old bridge.",
    terms: ["river"],
    spans: [],
    exact_words: false,
  };
  assert.deepEqual(quoteSpans(a), []);
  assert.equal(noExactWords(a), true);
  // Not even a stray span a server might send with it.
  assert.deepEqual(quoteSpans({ ...a, spans: [[4, 9]] }), []);
});

test("other rules and older rows say nothing about exact words", () => {
  assert.equal(noExactWords({ kind: "keyword", quote: "x", exact_words: null }), false);
  assert.equal(noExactWords({ kind: "llm", quote: "x" }), false);
  // A rule in words from before the words were kept marks nothing: none is made up from terms.
  assert.deepEqual(
    quoteSpans({
      kind: "llm",
      quote: "Flood warning tonight.",
      terms: ["flood"],
      spans: [],
      exact_words: null,
    }),
    [],
  );
});

test("a keyword alert marks the server's spans, and a row from before them has its terms looked up", () => {
  const quote = "🌊 Flood warning: the flood barrier is closed.";
  const spans = [at(quote, "Flood"), at(quote, "flood", 10)];
  assert.deepEqual(
    quoteSpans({ kind: "keyword", quote, terms: ["flood"], spans, exact_words: null }),
    spans,
  );
  assert.deepEqual(quoteSpans({ kind: "keyword", quote, terms: ["flood"], spans: [] }), spans);
  assert.deepEqual(quoteSpans({ kind: "keyword", quote, terms: ["flood"] }), spans);
});

test("the quoted line's hits for the rules an alert covers are marked with its own, overlaps joined", () => {
  const quote = "Road closed: the ring road is closed after a crash.";
  const own = [at(quote, "ring road")];
  const said = {
    text: quote,
    hits: [
      { rule: "road-closed", alert: 7, spans: [at(quote, "ring road is closed")] },
      { rule: "crash", alert: 8, spans: [at(quote, "crash")] },
      { rule: "other", alert: 9, spans: [at(quote, "Road")] },
    ],
  };
  const spans = quoteSpans({ id: 7, kind: "keyword", quote, spans: own }, said, [
    "road-closed",
    "crash",
  ]);
  assert.deepEqual(marked(quote, spans), ["ring road is closed", "crash"]);
  // A line that isn't the quote (its text changed, or another line) lends nothing.
  assert.deepEqual(
    quoteSpans({ id: 7, kind: "keyword", quote, spans: own }, { ...said, text: "else" }, ["crash"]),
    own,
  );
});

test("spans that don't fit the quote are cut to it or left out", () => {
  assert.deepEqual(mergeSpans([[3, 99], [-2, 1], [5, 5], ["a", 2], [1], null, [8, 6]], 10), [
    [0, 1],
    [3, 10],
  ]);
  assert.deepEqual(mergeSpans("nonsense", 10), []);
  assert.deepEqual(
    mergeSpans(
      [
        [2, 5],
        [4, 7],
        [7, 9],
      ],
      10,
    ),
    [
      [2, 7],
      [7, 9],
    ],
  );
});

test("marking never splits a character made of two UTF-16 units, nor marks over an earlier mark", () => {
  const text = "𝒜𝒷𝒸 🌊 storm 洪水";
  const parts = markParts(text, [
    [0, 1, "low"],
    [6, 11, "high"],
    [8, 13, "medium"],
    [12, 14, "critical"],
  ]);
  assert.deepEqual(parts, [
    { text: "𝒜", mark: "low" },
    { text: "𝒷𝒸 🌊 ", mark: null },
    { text: "storm", mark: "high" },
    { text: " ", mark: null },
    { text: "洪水", mark: "critical" },
  ]);
  assert.equal(parts.map((p) => p.text).join(""), text);
  assert.deepEqual(markParts("", []), [{ text: "", mark: null }]);
  assert.deepEqual(markParts("abc", [[1, 50, "low"]]), [
    { text: "a", mark: null },
    { text: "bc", mark: "low" },
  ]);
});

test("a history line's hits mark the same way, a rule in words' exact words among them", () => {
  // As GET /api/v1/utterances gives a line: each hit with its spans in the line's text.
  const text = "🔔 Atención: se pide a los vecinos que abandonen sus casas.";
  const hits = [
    { rule: "leave-homes", severity: "high", spans: [at(text, "abandonen sus casas")] },
  ];
  const parts = markParts(
    text,
    hits.flatMap((h) => h.spans.map(([a, b]) => [a, b, h.severity])),
  );
  assert.deepEqual(
    parts.filter((p) => p.mark).map((p) => p.text),
    ["abandonen sus casas"],
  );
});
