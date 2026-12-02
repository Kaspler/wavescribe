// Display settings: this reader's language, text size, theme, look and waterfall colours. Kept in
// this browser. Which stations this device shows is chosen in the station list itself (Edit list).
// The reading choices are Aa's in Read's bar (shell/ReadBar.tsx); the look's are Settings → Display
// (shell/DisplayPage.tsx).
import { langName, langNameEn, sameLang, shownLang } from "../lib/lang";
import { S } from "../lib/live";
import {
  LOOKS,
  P,
  type Look,
  type Size,
  type Theme,
  fallOf,
  lookOf,
  setPrefs,
  visible,
} from "../lib/prefs";
import { useTopics } from "../lib/store";
import { Check, Segmented, Select } from "../components/ui";
import { T } from "./strings";

const SIZES: { value: Size; label: React.ReactNode; name: string }[] = [
  { value: "s", label: <span style={{ fontSize: 12 }}>A</span>, name: "Small" },
  { value: "m", label: <span style={{ fontSize: 14 }}>A</span>, name: "Medium" },
  { value: "l", label: <span style={{ fontSize: 17 }}>A</span>, name: "Large" },
  { value: "xl", label: <span style={{ fontSize: 20 }}>A</span>, name: "Extra large" },
];

/** What reading asks of a device: the language it reads in, the text's size, and the original
 * beside a translation. Aa in Read's bar holds these. */
export function ReadingChoices() {
  useTopics("prefs", "state");
  const targets = [...new Set(S.stations.flatMap((s) => s.translate_to))];
  const missing = P.lang
    ? S.stations.filter((s) => visible(s.id) && !sameLang(shownLang(s, P.lang), P.lang))
    : [];
  return (
    <>
      <div className="set-row">
        <label className="set-label" htmlFor="pref-lang">
          {T.readIn}
        </label>
        <Select
          id="pref-lang"
          value={targets.includes(P.lang || "") ? P.lang! : ""}
          onChange={(e) => setPrefs({ lang: e.target.value })}
          options={[
            ["", T.originalLanguage],
            ...targets.map((t) => [t, langName(t)] as [string, string]),
          ]}
        />
        {missing.length > 0 && (
          <p className="set-hint">
            Not translated into {langNameEn(P.lang!)}: {missing.map((s) => s.name).join(", ")}.{" "}
            {missing.length === 1 ? "It shows its" : "They show their"} own language or{" "}
            {missing.length === 1 ? "its" : "their"} first translation.
          </p>
        )}
      </div>
      <div className="set-row">
        <span className="set-label" id="pref-size">
          {T.textSize}
        </span>
        <Segmented
          label={T.textSize}
          value={P.size}
          onChange={(size) => setPrefs({ size })}
          options={SIZES}
        />
      </div>
      <Check checked={P.src} onChange={(src) => setPrefs({ src })}>
        {T.showOriginal}
      </Check>
    </>
  );
}

/** How the page looks on this device: light or dark, the look, and the waterfall's colours
 * (Settings → Display, shell/DisplayPage.tsx). */
export function LookChoices() {
  useTopics("prefs");
  return (
    <>
      <div className="set-row">
        <span className="set-label">{T.theme}</span>
        <Segmented<Theme>
          label={T.theme}
          value={P.theme}
          onChange={(theme) => setPrefs({ theme })}
          options={[
            { value: "", label: "Auto" },
            { value: "light", label: "Light" },
            { value: "dark", label: "Dark" },
          ]}
        />
      </div>
      <div className="set-row">
        <label className="set-label" htmlFor="pref-look">
          {T.look}
        </label>
        <Select
          id="pref-look"
          value={lookOf(P.look).value}
          onChange={(e) => setPrefs({ look: e.target.value as Look, fall: "" })}
          options={LOOKS.map(
            (l) =>
              [l.value, l.value === "chart" ? `${l.name} (default)` : l.name] as [string, string],
          )}
        />
      </div>
      <div className="set-row">
        <span className="set-label">{T.waterfall}</span>
        {/* The look's own map is no choice at all: picking it again follows the look from then on. */}
        <Segmented<"sea" | "warm">
          label={T.waterfall}
          value={fallOf()}
          onChange={(fall) => setPrefs({ fall: fall === lookOf(P.look).fall ? "" : fall })}
          options={[
            { value: "sea", label: "Sea" },
            { value: "warm", label: "Warm" },
          ]}
        />
      </div>
    </>
  );
}

/** Where the work runs, and any licence that limits it. */
export function About() {
  useTopics("state");
  return (
    <p className="set-about">
      {S.mtModel ? "Speech recognition and translation run" : "Speech recognition runs"} offline, on{" "}
      {S.manage ? "this machine" : "the machine Wavescribe runs on"}.
      {S.noncommercial.length > 0 && <> Non-commercial use only: {S.noncommercial.join(", ")}.</>}
    </p>
  );
}
