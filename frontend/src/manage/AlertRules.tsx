// Alerts: the rules that listen for what matters, and what happens when one fires.
import { offerLanguages, ownLanguages } from "../lib/offer";
import { useEffect, useRef, useState } from "react";
import { S, running } from "../lib/live";
import { langNameEn } from "../lib/lang";
import { type MenuApi, useMenu } from "../lib/menu";
import { canMute, isMuted, whenMuteEnds } from "../lib/mutes";
import { noText } from "../lib/station";
import { useTopics } from "../lib/store";
import { MuteMenu, MutedLine } from "../components/MuteMenu";
import { takeRules } from "../reading/ruleMutes";
import { withoutWordLists } from "../reading/rulesNote";
import { T } from "../reading/strings";
import { offSaid } from "./off";
import {
  ActButton,
  Advanced,
  Button,
  Check,
  ChoiceChips,
  ConfirmButton,
  Field,
  Input,
  LangPicker,
  LinkButton,
  Section,
  Segmented,
  Select,
  Switch,
  Table,
  Tag,
  Textarea,
  act,
  toast,
  NeedLine,
  cx,
  useNeeds,
} from "../components/ui";
import { AlertSound } from "./AlertSound";
import { soundChoice } from "./soundChoice";
import { type Any, ApiError, v1 } from "../lib/http";
import { TRY_TEXT_MAX } from "../lib/limits";
import { usePoll } from "../lib/poll";
import { andWords } from "../lib/words";
import { SEVERITIES, SEV_WORD, knownLangs } from "./api";
import {
  boxHeard,
  boxLanguage,
  boxPlaceholder,
  boxWords,
  lines,
  needsWords,
  ruleBody,
  savedTerms,
} from "./drafts";
import { takeSuggestions } from "./suggest";
import { withoutModelLine } from "./checks";
import { SummarySchedule } from "./SummarySchedule";
import { topicLanguages } from "./wordLists";
import { matchesLine, uncoveredLines, wordsGap } from "./coverage";
import { RULE_NAME, ruleId, ruleNamed } from "./ruleId";

/** Said under the page's heading, whatever follows: what an alert can and can't be relied on for. */
const NOT_A_WARNING_SYSTEM = (
  <p className="m-standing">
    Alerts are a help, not a warning system. One may come late, be wrong, or not come at all, and no
    alert doesn't mean nothing is happening. Don't rely on Wavescribe where life, health or property
    is at stake: follow official warnings and the emergency services.
  </p>
);

export function AlertRules() {
  return (
    <>
      {NOT_A_WARNING_SYSTEM}
      <RulesPage />
    </>
  );
}

function RulesPage() {
  const {
    data: v,
    error,
    reload,
    setData,
  } = usePoll(async () => {
    const [rules, st]: Any[] = await Promise.all([
      v1("GET", "/api/v1/rules"),
      v1("GET", "/api/v1/stations"),
    ]);
    return { ...rules, stations: st.stations as Any[] };
  }, null);
  const [editing, setEditing] = useState<Any | null>(null);
  // One menu to mute a rule, opened from its row; the alerts' cards learn of each change, and a
  // mute's end, which no event announces, is counted to here and the rules asked for again.
  const muteMenu = useMenu("ru-mute");
  useEffect(() => {
    takeRules(v?.rules);
    return whenMuteEnds(v?.rules, () => void reload());
  }, [v]);
  if (!v)
    return <p className="m-loading">{error ? `Couldn't load the rules: ${error}` : "Loading…"}</p>;
  if (!v.enabled) {
    return (
      <>
        <Section id="al-off" title="Alerts are off">
          <p className="m-line">
            {offSaid(v.alerts_off) ??
              "This run was started with --no-alerts. Without config/alerts.toml the example rules in config/alerts.example.toml apply; copy it to make your own."}
          </p>
        </Section>
        <SummarySchedule stations={v.stations} />
      </>
    );
  }
  const redraw = (fresh: Any) => setData({ ...fresh, stations: v.stations });
  return (
    <>
      <Section
        id="al-rules"
        title="Rules"
        description={`${v.file ? `From ${v.file.split(/[\\/]/).pop()} and this page.` : "Made on this page."} Words to listen for match in each station's own language. A situation described in your words is checked by the model against what each station said, about every 45 s.`}
        actions={
          <>
            <Button icon="plus" onClick={() => setEditing({ kind: "keyword" })}>
              Words to listen for
            </Button>
            <Button icon="plus" onClick={() => setEditing({ kind: "llm" })}>
              Describe it in your words
            </Button>
          </>
        }
      >
        {Array.isArray(v.uncovered) ? (
          <CoverNote
            v={v}
            onAdd={(lang) => {
              setEditing({ kind: "keyword", terms: { [lang]: [] } });
              focusSoon(`ru-t-${lang}`);
            }}
            onWords={() => {
              setEditing({ kind: "llm" });
              focusSoon("ru-prompt");
            }}
          />
        ) : (
          <WordListNote rules={v.rules} packs={v.packs} />
        )}
        <ModelNote rules={v.rules} llm={v.llm} />
        {editing && (
          <RuleEditor
            key={editing.id || `${editing.kind}:${Object.keys(editing.terms || {}).join()}`}
            r={editing}
            v={v}
            onSaved={(fresh) => {
              redraw(fresh);
              setEditing(null);
            }}
            onCancel={() => setEditing(null)}
          />
        )}
        <ul className="m-list">
          {v.rules.map((r: Any) => (
            <RuleRow
              key={r.id}
              r={r}
              packs={v.packs}
              redraw={redraw}
              onEdit={() => setEditing(r)}
              muteMenu={muteMenu}
            />
          ))}
        </ul>
        <MuteMenu
          menu={muteMenu}
          name={ruleTitle(muteMenu.of ?? "")}
          then={(view, id) => {
            redraw(view);
            return `ru-unmute-${id}`;
          }}
        />
        <div className="m-row">
          <span className="m-hint rd-inline">About a station rather than what it says:</span>
          <Button
            size="sm"
            variant="ghost"
            icon="plus"
            onClick={() => setEditing({ kind: "silence" })}
          >
            Station silent
          </Button>
          <Button
            size="sm"
            variant="ghost"
            icon="plus"
            onClick={() => setEditing({ kind: "traffic" })}
          >
            Traffic announcement
          </Button>
        </div>
      </Section>
      <TryRules stations={v.stations} />
      <Delivery v={v} reload={reload} />
      <SummarySchedule stations={v.stations} />
    </>
  );
}

/** Once the editor that opens is drawn, the field the action named takes the cursor. */
const focusSoon = (id: string) => window.setTimeout(() => document.getElementById(id)?.focus(), 60);

/** Above the rules: each language of the stations being written down now that no keyword rule
 * that is on has words for, a line each, naming its stations and what to do (the rules view's
 * `uncovered`, coverage.ts). It says what is, quietly: no warning colour, no alarm. "Add words
 * in French" opens a new rule of words with French among its lists; "a rule in words" is offered
 * only while a model can read for one. */
function CoverNote({
  v,
  onAdd,
  onWords,
}: {
  v: Any;
  onAdd: (lang: string) => void;
  onWords: () => void;
}) {
  useTopics("state");
  const name = (id: string) =>
    v.stations.find((s: Any) => s.id === id)?.name || S.byId[id]?.name || id;
  const lines = uncoveredLines(v.uncovered, v.llm?.code, langNameEn, name);
  if (!lines.length) return null;
  return (
    <div className="m-cover">
      {lines.map((l) => (
        <p key={l.language}>
          {l.lead}{" "}
          <button type="button" className="rd-link" onClick={() => onAdd(l.language)}>
            {l.add}
          </button>
          {l.words && (
            <>
              , or use{" "}
              <button type="button" className="rd-link" onClick={onWords}>
                a rule in words
              </button>
            </>
          )}
          .
        </p>
      ))}
    </div>
  );
}

/** Before a server said `uncovered`: in the words of the reading page's bell, none of the
 * stations being written down now is in a language with a word list for the topics of the rules
 * that are on, so those rules can't match there; words of your own and a rule in plain language
 * can. */
function WordListNote({ rules, packs }: { rules: Any[]; packs: Any }) {
  useTopics("state", "status");
  const lists = topicLanguages(rules, packs);
  // The stations being written down here now, as the bell counts them.
  const heard = S.stations.filter(
    (s) => running(s.id) && s.transcribe && !noText(s) && !s.listen_only_run && s.kind !== "remote",
  );
  const without = withoutWordLists(lists, heard);
  if (!without) return null;
  return (
    <div className="m-note">
      <p>
        {T.alertsNoWordList(without.map(langNameEn), (lists || []).map(langNameEn))}{" "}
        {T.alertsAnyLanguage}
      </p>
    </div>
  );
}

/** Above the rules, never quiet about it: while no model can read for them, the rules described
 * in words read nothing and matches the model should confirm go unchecked (checks.ts). */
function ModelNote({ rules, llm }: { rules: Any[]; llm: Any }) {
  const line = withoutModelLine(rules, llm);
  if (!line) return null;
  return (
    <div className="m-note">
      <p>{line}</p>
      <LinkButton size="sm" variant="secondary" icon="right" href="#/settings/languages">
        Languages
      </LinkButton>
    </div>
  );
}

/** What an alert of this severity does, from the actions set under What happens on an alert. */
function sevDoes(v: Any, sev: string): string {
  const acts: string[] = v.actions?.[sev] || [];
  const ways = [
    acts.includes("notify") && "as a notification",
    ...acts
      .filter((a) => a.startsWith("speak:"))
      .map((a) => `read aloud in ${langNameEn(a.slice(6))}`),
  ].filter(Boolean);
  return `${SEV_WORD[sev]}: shown on the page${ways.length ? `, ${ways.join(" and ")}` : " only"}${acts.includes("log") ? ", and logged" : ""}.`;
}

function SevMark({ sev }: { sev: string }) {
  return (
    <span className={`sev sev-${sev}`}>
      <i aria-hidden="true" />
      {SEV_WORD[sev] || sev}
    </span>
  );
}

/** The languages that have a ready-made word list for a topic (config/keywords). */
const listsFor = (packs: Any, topic: string) =>
  Object.keys(packs || {}).filter((l) => packs[l].topics?.[topic]);

/** "5 minutes", "30 seconds": how long a silence rule waits. */
/** macOS's sound-effect voices (singing, bells, robots): offered last, as they don't suit an
 * alert read aloud. */
const NOVELTY = new Set([
  "Albert",
  "Bad News",
  "Bahh",
  "Bells",
  "Boing",
  "Bubbles",
  "Cellos",
  "Good News",
  "Jester",
  "Organ",
  "Superstar",
  "Trinoids",
  "Whisper",
  "Wobble",
  "Zarvox",
]);

/** A rule's id as words: "ring-road" → "Ring road", as the alerts list names it. */
const ruleTitle = (id: string) => id.replace(/[-_]+/g, " ").replace(/^./, (c) => c.toUpperCase());

const span = (min: number) =>
  min < 1
    ? `${Math.round(min * 60)} seconds`
    : min === 1
      ? "1 minute"
      : `${+min.toFixed(1)} minutes`;

/** The kinds of rule this page writes, in its own words; a rule of another kind is listed as it
 * is and left alone. */
const KINDS: Record<string, { tag: string; title: string }> = {
  keyword: { tag: "words", title: "New rule: words to listen for" },
  llm: { tag: "described", title: "New rule: described in your words" },
  silence: { tag: "station silent", title: "New rule: a station goes silent" },
  traffic: { tag: "traffic", title: "New rule: a traffic announcement" },
};
/** What becomes of a match the model couldn't check (no model, too busy, no answer in 90 s): a
 * keyword rule's `unverified`, with `verify`. "lower" is the server's default. */
const UNVERIFIED = [
  {
    value: "lower",
    label: "One step lower",
    hint: "Raised at once, one severity lower than it would have been, and marked “not checked”. The default.",
  },
  {
    value: "announce",
    label: "Its own severity",
    hint: "Raised at once at the severity it would have had, marked “not checked”.",
  },
  {
    value: "hold",
    label: "Wait for the check",
    hint: "Shown as Low while the model is asked again, then raised if it confirms the match. With no answer within 10 minutes, raised one severity lower.",
  },
] as const;
const SILENCE_MINUTES = [0.5, 1440] as const; // the server's limits (rules/__init__.py)
const SILENCE_DB = [-120, 0] as const;

function RuleRow({
  r,
  packs,
  redraw,
  onEdit,
  muteMenu,
}: {
  r: Any;
  packs: Any;
  redraw: (v: Any) => void;
  onEdit: () => void;
  muteMenu: MenuApi;
}) {
  const known = !!KINDS[r.kind];
  // Muted, its row says until when, with the way back; a rule that is on can be muted from here.
  const muted = canMute(r) && isMuted(r, Date.now() / 1000);
  // The languages it has words for, said once for the rule (coverage.ts); from a server that
  // doesn't say, per topic as before.
  const matches = (r.kind ?? "keyword") === "keyword" ? matchesLine(r.languages, langNameEn) : null;
  const topic = (t: string) => {
    if (r.languages !== undefined) return `topic ${t.replace(/_/g, " ")}`;
    const langs = listsFor(packs, t);
    return `topic ${t.replace(/_/g, " ")} (${langs.length ? `word lists in ${langs.map(langNameEn).join(", ")}` : "no word list yet"})`;
  };
  const what = !known
    ? `This page can't edit a rule of kind ${r.kind}; it runs as alerts.toml says.`
    : r.kind === "llm"
      ? `“${r.prompt}”`
      : r.kind === "silence"
        ? `Station silent: tells you when a station sends no audio for ${span(r.after_minutes ?? 5)}.`
        : r.kind === "traffic"
          ? "Traffic announcement: tells you when an FM station starts one."
          : [
              ...(r.topics || []).map(topic),
              ...Object.entries(r.terms || {}).map(
                ([l, ws]) => `${langNameEn(l)}: ${(ws as string[]).join(", ")}`,
              ),
              ...(r.regex?.length
                ? [`${r.regex.length} ${r.regex.length === 1 ? "pattern" : "patterns"}`]
                : []),
            ].join(" · ");
  return (
    <li className={`m-item${r.enabled ? "" : " is-off"}`}>
      <div className="m-item-head">
        <Switch
          checked={r.enabled}
          label={ruleTitle(r.id)}
          hideLabel
          onChange={(on) =>
            act(
              async () =>
                redraw(
                  await v1("POST", "/api/v1/rules/{id}/enable", {
                    params: { id: r.id },
                    body: { on },
                  }),
                ),
              on ? "Rule on" : "Rule off",
            )
          }
        />
        <strong className="mono">{r.id}</strong>
        <SevMark sev={r.severity} />
        <Tag tone={known ? "neutral" : "muted"}>{known ? KINDS[r.kind].tag : r.kind}</Tag>
        {r.origin === "page" ? (
          <Tag tone="accent">added here</Tag>
        ) : (
          <Tag tone="muted">alerts.toml</Tag>
        )}
        {r.verify && <Tag>model confirms</Tag>}
        <span className="m-spacer" />
        {canMute(r) && r.enabled && !muted && (
          <Button
            id={`ru-mute-${r.id}`}
            size="sm"
            variant="ghost"
            icon="bellOff"
            {...muteMenu.opener(r.id, `Mute ${ruleTitle(r.id)}`)}
          >
            Mute…
          </Button>
        )}
        {known && (
          <Button size="sm" variant="ghost" icon="edit" onClick={onEdit}>
            {r.origin === "page" ? "Edit" : "Change here"}
          </Button>
        )}
        {r.origin === "page" && (
          <ConfirmButton
            size="sm"
            icon="trash"
            confirm={`Delete ${r.id}`}
            onConfirm={() =>
              act(
                async () =>
                  redraw(await v1("DELETE", "/api/v1/rules/{id}", { params: { id: r.id } })),
                "Deleted",
              )
            }
          >
            Delete
          </ConfirmButton>
        )}
      </div>
      <p className="m-item-sub">
        {what || "–"}
        {r.near?.length ? ` · more severe near ${r.near.join(", ")}` : ""}
        {r.min_mentions > 1 ? ` · after ${r.min_mentions} mentions` : ""}
        {r.stations?.length
          ? ` · only ${r.stations.map((id: string) => S.byId[id]?.name || id).join(", ")}`
          : ""}
      </p>
      {matches && <p className="m-item-sub">{matches}</p>}
      {muted && (
        <MutedLine
          rule={r.id}
          until={r.muted_until}
          unmuteId={`ru-unmute-${r.id}`}
          className="m-item-sub"
          then={(view, id) => {
            redraw(view);
            return `ru-mute-${id}`;
          }}
        >
          {T.ruleMutedSays}
        </MutedLine>
      )}
    </li>
  );
}

function RuleEditor({
  r,
  v,
  onSaved,
  onCancel,
}: {
  r: Any;
  v: Any;
  onSaved: (v: Any) => void;
  onCancel: () => void;
}) {
  const kind: string = r.kind || "keyword";
  const llm = kind === "llm",
    silence = kind === "silence",
    traffic = kind === "traffic";
  const words = kind === "keyword";
  // An FM station's traffic flag comes with its RDS, so only receiver stations can raise one.
  const stations: Any[] = traffic ? v.stations.filter((s: Any) => s.kind === "sdr") : v.stations;
  // A new rule's id follows its first words until it is typed in under Advanced.
  const [typedId, setTypedId] = useState<string | null>(r.id || null);
  const [sev, setSev] = useState(r.severity || "medium");
  const [mentions, setMentions] = useState(String(r.min_mentions || 1));
  const [only, setOnly] = useState<string[]>(r.stations || []);
  const [prompt, setPrompt] = useState(r.prompt || "");
  const [more, setMore] = useState<string[]>([]);
  const langs = [
    ...new Set([
      ...v.stations.map((s: Any) => s.language.split("-")[0]),
      ...Object.keys(r.terms || {}),
      ...more,
    ]),
  ].filter((l) => l && l !== "auto") as string[];
  const [terms, setTerms] = useState<Record<string, string>>(
    Object.fromEntries(langs.map((l) => [l, (r.terms?.[l] || []).join("\n")])),
  );
  const [topics, setTopics] = useState<string[]>(r.topics || []);
  const [near, setNear] = useState<string[]>(r.near || []);
  const [verify, setVerify] = useState(!!r.verify);
  const [unverified, setUnverified] = useState<string>(
    UNVERIFIED.some((u) => u.value === r.unverified) ? r.unverified : "lower",
  );
  const takesUnverified = !!v.rule_keys?.keyword?.includes("unverified"); // a server from before it doesn't
  const [regex, setRegex] = useState<string>((r.regex || []).join("\n"));
  const [regexErr, setRegexErr] = useState<string | null>(null);
  const [after, setAfter] = useState(String(r.after_minutes ?? 5));
  const [level, setLevel] = useState(String(r.level_db ?? -50));
  const [mine, setMine] = useState("");
  // What the last suggestions said beside the lists: per language, and once for all.
  const [said, setSaid] = useState<{ notes: Record<string, string>; note: string | null }>({
    notes: {},
    note: null,
  });
  const [saving, setSaving] = useState(false);
  const box = useRef<HTMLDivElement>(null);
  useEffect(() => {
    box.current?.scrollIntoView({ behavior: "smooth", block: "nearest" });
  }, []);
  const packs = Object.values(v.packs || {}) as Any[];
  const topicOpts = [...new Set(packs.flatMap((p) => Object.keys(p.topics)))].sort();
  const placeOpts = [...new Set(packs.flatMap((p) => p.places))].sort() as string[];
  const inRange = (x: string, [lo, hi]: readonly [number, number]) =>
    x.trim() !== "" && +x >= lo && +x <= hi;
  const yours = words ? boxLanguage(ownLanguages()) : null;
  // What the rule listens for, as it is saved: the check below counts this and nothing else.
  const saved = words
    ? savedTerms(Object.fromEntries(langs.map((l) => [l, terms[l] || ""])), mine, yours)
    : {};
  const firstWords = llm
    ? prompt
    : words
      ? (yours && boxWords(mine)[0]) ||
        langs.map((l) => lines(terms[l] || "")[0]).find(Boolean) ||
        topics[0] ||
        ""
      : "";
  const id =
    typedId ??
    ruleId(
      firstWords,
      kind,
      (v.rules || []).map((x: Any) => x.id),
    );
  // the stations' languages this rule has no words for yet, said while it is made
  const gap = words
    ? wordsGap(
        v.stations.map((s: Any) =>
          String(s.language || "")
            .split("-")[0]
            .toLowerCase(),
        ),
        [...Object.keys(saved), ...topics.flatMap((t) => listsFor(v.packs, t))],
        lines(regex).length > 0,
        langNameEn,
      )
    : null;
  // What the rule still needs, said where it is asked, in the order the form asks (lib/needs.ts).
  const { told, need, press } = useNeeds([
    ...(silence && !inRange(after, SILENCE_MINUTES)
      ? [
          {
            id: "ru-after",
            say: `Give how long, from ${span(SILENCE_MINUTES[0])} to a day, in minutes.`,
          },
        ]
      : []),
    ...(llm && !prompt.trim()
      ? [{ id: "ru-prompt", say: "Say what the radio would say that should alert you." }]
      : []),
    ...(words && needsWords(saved, topics, lines(regex))
      ? [{ id: "ru-words", say: "Give at least one word or phrase to listen for." }]
      : []),
    ...(!id.trim() ? [{ id: "ru-id", say: "Give the rule a name." }] : []),
    // /api/v1 turns down any other name in its own words (a pattern), so the form says it
    ...(id.trim() && !ruleNamed(id.trim())
      ? [
          {
            id: "ru-id",
            say: "Give the rule a name of lowercase letters, digits, dashes and underscores, starting with a letter or digit.",
          },
        ]
      : []),
    ...(silence && !inRange(level, SILENCE_DB)
      ? [{ id: "ru-level", say: `Give a level from ${SILENCE_DB[0]} to ${SILENCE_DB[1]} dBFS.` }]
      : []),
  ]);
  const fields = (): Any => {
    const f: Any = { id: id.trim(), severity: sev, stations: only };
    if (!r.id) f.kind = kind;
    if (llm || words) f.min_mentions = +mentions > 1 ? +mentions : 1;
    if (llm) f.prompt = prompt.trim();
    if (silence) Object.assign(f, { after_minutes: +after, level_db: +level });
    if (words) {
      Object.assign(f, { terms: saved, topics, near, verify, regex: lines(regex) });
      if (takesUnverified) f.unverified = unverified; // left out with verify off (ruleBody)
    }
    return f;
  };
  // A bad pattern is the server's to judge (Python's regular expressions): its words go beside
  // the field rather than into a passing message.
  const save = async () => {
    setSaving(true);
    setRegexErr(null);
    try {
      const { body, dropped } = ruleBody(r.id ? r : null, fields(), v.rule_keys?.[kind]);
      onSaved(await v1("POST", "/api/v1/rules", { body: body as { id: string } }));
      toast(
        dropped.length
          ? `Rule saved without ${dropped.length === 1 ? "the key" : "the keys"} ${andWords(dropped)} from alerts.toml, which this version doesn't take`
          : "Rule saved",
      );
    } catch (e) {
      const msg = (e as Error).message;
      if (words && /: regex /.test(msg)) setRegexErr(msg.replace(/^rule [^:]+: /, ""));
      else toast(msg, true);
    } finally {
      setSaving(false);
    }
  };
  // The answer says per language the words or why none came; when none came at all it is a
  // refusal with the same fields beside it (code no_suggestions), so nothing reads as added.
  const suggest = async () => {
    const asked = langs;
    let answer: Any;
    try {
      answer = await v1("POST", "/api/v1/rules/suggest", {
        body: { terms: boxWords(mine), languages: asked },
      });
    } catch (e) {
      if (!(e instanceof ApiError) || e.code !== "no_suggestions") throw e;
      answer = { ...e.data, error: e.message };
    }
    const s = takeSuggestions(terms, asked, answer, langNameEn);
    setTerms((cur) => takeSuggestions(cur, asked, answer).terms); // over what was typed meanwhile
    setSaid({ notes: s.notes, note: s.note });
    toast(s.toast, s.bad);
  };
  return (
    <div ref={box} className="m-panel">
      <div className="m-panel-head">
        <h4>{r.id ? `Rule ${r.id}` : KINDS[kind].title}</h4>
        <Button size="sm" variant="ghost" icon="close" aria-label="Close" onClick={onCancel} />
      </div>
      {r.origin === "file" && (
        <p className="m-hint">
          Saving makes a page copy that replaces the alerts.toml rule; delete the copy to go back.
        </p>
      )}
      <div className="m-form">
        {silence && (
          <Field
            id="ru-after"
            need={need("ru-after")}
            told={told}
            label="Silent for (minutes)"
            hint={`Tells you when a running station sends no audio, or only dead air, for this long: from ${span(SILENCE_MINUTES[0])} to a day. Once its audio is back, the alert says so.`}
          >
            <Input
              id="ru-after"
              type="number"
              min={SILENCE_MINUTES[0]}
              max={SILENCE_MINUTES[1]}
              step={0.5}
              value={after}
              onChange={(e) => setAfter(e.target.value)}
              className="input-short"
            />
          </Field>
        )}
        {traffic && (
          <p className="m-line field-wide">
            Tells you when an FM station starts a traffic announcement, which it flags in RDS, the
            data it sends with its name. Only stations on a receiver send it; more announcements
            within the cooldown join the same alert.
          </p>
        )}
        {llm ? (
          <Field
            id="ru-prompt"
            need={need("ru-prompt")}
            told={told}
            wide
            label="Alert when the radio says that…"
            hint="In any language. The model on this machine reads what each station said, about every 45 s, and says why it matches; matches go through the same cooldown and actions. It decides alone, and can miss what you mean or misread what was said."
          >
            <Textarea
              id="ru-prompt"
              rows={3}
              value={prompt}
              placeholder="e.g. residents are told to leave their homes or to stay indoors"
              onChange={(e) => setPrompt(e.target.value)}
            />
          </Field>
        ) : (
          words && (
            <>
              <div
                className={cx("field field-wide", need("ru-words") && "is-needed")}
                data-need={need("ru-words") ? "ru-words" : undefined}
              >
                <span className="field-label">
                  Words and phrases{need("ru-words") && <span className="field-need">Needed</span>}
                </span>
                <div className="m-row">
                  <Input
                    value={mine}
                    lang={yours ?? undefined}
                    placeholder={boxPlaceholder(yours, langNameEn)}
                    aria-label="Words and phrases"
                    className="m-grow"
                    onChange={(e) => setMine(e.target.value)}
                  />
                  <ActButton icon="ask" disabled={!mine.trim()} run={suggest}>
                    Suggest in each language
                  </ActButton>
                </div>
                {need("ru-words") && <NeedLine need={need("ru-words")!} told={told} />}
                <p className="field-hint">
                  {yours && <>{boxHeard(yours, langNameEn)} </>}
                  {said.note ||
                    "The model proposes how broadcasters say it in each station's language, one language at a time, in up to two minutes. Its words can be wrong: check each one before saving. Matching itself never translates."}
                </p>
              </div>
              {langs.map((l) => (
                <Field
                  key={l}
                  id={`ru-t-${l}`}
                  label={`In ${langNameEn(l)}`}
                  hint={
                    said.notes[l] ? (
                      <>{said.notes[l]} As the radio says it, one per line.</>
                    ) : (
                      "As the radio says it, one per line."
                    )
                  }
                >
                  <Textarea
                    id={`ru-t-${l}`}
                    rows={3}
                    lang={l}
                    value={terms[l] || ""}
                    placeholder="One word or phrase per line"
                    onChange={(e) => setTerms({ ...terms, [l]: e.target.value })}
                  />
                </Field>
              ))}
              {gap && (
                <p className="m-hint field-wide" role="status">
                  {gap}
                </p>
              )}
              <Field
                id="ru-more"
                label="Words in another language"
                hint="For a station added later, or one that switches language."
              >
                <LangPicker
                  id="ru-more"
                  value=""
                  onChange={(t) => {
                    const l = t.split("-")[0].toLowerCase();
                    if (!langs.includes(l)) setMore([...more, l]);
                  }}
                  options={knownLangs().filter(
                    (t) => !langs.includes(t.split("-")[0].toLowerCase()),
                  )}
                  placeholder="Add a language"
                />
              </Field>
              {topicOpts.length > 0 && (
                <Field
                  label="Ready-made word lists"
                  wide
                  hint={`Topics with a word list for each language, from config/keywords. The lists that come with Wavescribe were written by the project as a starting point, and can be edited (Help, under Get alerts, says how); here there are lists in ${
                    Object.keys(v.packs || {})
                      .map(langNameEn)
                      .join(", ") || "no language yet"
                  }. Words of your own and a rule described in plain language work in any language.`}
                >
                  <ChoiceChips
                    label="Topics"
                    options={topicOpts.map((t) => [t, t.replace(/_/g, " ")] as [string, string])}
                    value={topics}
                    onChange={setTopics}
                  />
                </Field>
              )}
              {placeOpts.length > 0 && (
                <Field
                  label="More severe near"
                  hint="One level more severe when a place from this group is named."
                  wide
                >
                  <ChoiceChips label="Places" options={placeOpts} value={near} onChange={setNear} />
                </Field>
              )}
            </>
          )
        )}
        <Field
          label="Severity"
          hint={<>{sevDoes(v, sev)} Each level's actions are set under What happens on an alert.</>}
        >
          <Segmented
            label="Severity"
            value={sev}
            onChange={setSev}
            options={SEVERITIES.map((x) => ({ value: x, label: SEV_WORD[x] }))}
          />
        </Field>
      </div>
      <Advanced id="rule-editor">
        <div className="m-form">
          <Field
            id="ru-id"
            need={need("ru-id")}
            told={told}
            label="Name"
            hint={
              r.id
                ? "A saved rule keeps its name."
                : "Made from its first words, as the list of rules shows it. Lowercase letters, digits, dashes and underscores."
            }
          >
            <Input
              id="ru-id"
              value={id}
              pattern={RULE_NAME}
              disabled={!!r.id}
              onChange={(e) => setTypedId(e.target.value)}
              className="mono"
            />
          </Field>
          {(llm || words) && (
            <Field
              id="ru-min"
              label="Mentions before alerting"
              hint="2 or more ignores a passing reference; a real event gets repeated."
            >
              <Input
                id="ru-min"
                type="number"
                min={1}
                max={10}
                value={mentions}
                onChange={(e) => setMentions(e.target.value)}
                className="input-short"
              />
            </Field>
          )}
          {silence && (
            <Field
              id="ru-level"
              need={need("ru-level")}
              told={told}
              label="Dead air below (dBFS)"
              hint="Audio that never gets louder than this counts as silence: a transmitter on air with nothing on it. −50 suits most stations."
            >
              <Input
                id="ru-level"
                type="number"
                min={SILENCE_DB[0]}
                max={SILENCE_DB[1]}
                step={1}
                value={level}
                onChange={(e) => setLevel(e.target.value)}
                className="input-short"
              />
            </Field>
          )}
          <Field
            label="Only on these stations"
            hint={
              traffic && !stations.length
                ? "No station is on a receiver yet: every FM station counts once there is one."
                : "None selected: every station."
            }
            wide
          >
            <ChoiceChips
              label="Stations"
              options={stations.map((s) => [s.id, s.name] as [string, string])}
              value={only}
              onChange={setOnly}
            />
          </Field>
          {words && (
            <div className="field field-wide">
              <Check checked={verify} onChange={setVerify}>
                Let the model confirm each match in context before raising it above Low
              </Check>
              <p className="field-hint">Fewer false alarms, a few seconds later.</p>
            </div>
          )}
          {words && verify && takesUnverified && (
            <Field
              label="When a match can't be checked"
              wide
              hint={
                <>
                  {UNVERIFIED.find((u) => u.value === unverified)?.hint} The model may not answer:
                  none is loaded, it is busy, or 90 s pass.
                </>
              }
            >
              <Segmented
                label="When a match can't be checked"
                value={unverified}
                onChange={setUnverified}
                options={UNVERIFIED.map(({ value, label }) => ({ value, label }))}
              />
            </Field>
          )}
          {words && (
            <Field
              id="ru-regex"
              wide
              label="Patterns (regular expressions)"
              hint={
                <>
                  One per line, matched in any station's language, ignoring case: for words that
                  change, such as numbers. For example <code>\broad (closed|blocked)\b</code>.
                </>
              }
            >
              <Textarea
                id="ru-regex"
                rows={3}
                value={regex}
                spellCheck={false}
                className="mono"
                aria-invalid={regexErr ? true : undefined}
                aria-describedby={regexErr ? "ru-regex-err" : undefined}
                onChange={(e) => {
                  setRegex(e.target.value);
                  setRegexErr(null);
                }}
              />
              {regexErr && (
                <p className="m-trouble" id="ru-regex-err" role="alert">
                  {regexErr}
                </p>
              )}
            </Field>
          )}
        </div>
      </Advanced>
      <div className="m-actions">
        <Button variant="primary" busy={saving} onClick={press(save)}>
          Save rule
        </Button>
        <Button variant="ghost" onClick={onCancel}>
          Cancel
        </Button>
      </div>
    </div>
  );
}

function TryRules({ stations }: { stations: Any[] }) {
  const [text, setText] = useState("");
  const [lang, setLang] = useState(stations[0]?.language || "");
  const [hits, setHits] = useState<Any[] | null>(null);
  return (
    <Section
      id="al-try"
      title="Try a sentence"
      description="Nothing is raised: this only shows which word rules would match. Rules described in your words can't be tried here, because they need what was said around it."
    >
      <Textarea
        rows={2}
        value={text}
        maxLength={TRY_TEXT_MAX}
        lang={lang}
        placeholder="A sentence as the radio would say it"
        aria-label="Sentence to try"
        onChange={(e) => setText(e.target.value)}
      />
      <div className="m-row">
        <LangPicker
          value={lang}
          onChange={setLang}
          options={knownLangs(stations)}
          label="Its language"
          className="m-lang-filter"
        />
        <ActButton
          variant="primary"
          disabled={!text.trim() || !lang.trim()}
          run={async () =>
            setHits(
              (await v1("POST", "/api/v1/rules/try", { body: { text, language: lang } })).hits,
            )
          }
        >
          Try
        </ActButton>
        {hits && !hits.length && <span className="m-hint">No keyword rule matches.</span>}
      </div>
      {hits && hits.length > 0 && (
        <Table
          caption="Matches"
          cols={[
            { label: "Rule" },
            { label: "Severity" },
            { label: "Matched" },
            { label: "Places" },
          ]}
        >
          {hits.map((x, i) => (
            <tr key={i}>
              <td className="mono">{x.rule}</td>
              <td>
                <SevMark sev={x.severity} />
              </td>
              <td>{x.terms.join(", ")}</td>
              <td>{(x.places || []).join(", ") || "–"}</td>
            </tr>
          ))}
        </Table>
      )}
    </Section>
  );
}

function Delivery({ v, reload }: { v: Any; reload: () => Promise<void> }) {
  const voices = Object.keys(v.voices || {});
  const kinds = ["log", "notify", ...voices.map((l) => `speak:${l}`)];
  const label = (k: string) =>
    k === "log" ? "Log" : k === "notify" ? "Notification" : `Speak ${langNameEn(k.slice(6))}`;
  const [matrix, setMatrix] = useState<Record<string, string[]>>(
    Object.fromEntries(SEVERITIES.map((s) => [s, v.actions[s] || []])),
  );
  const [notifyLang, setNotifyLang] = useState(v.delivery.notify_language || "");
  const [sound, setSound] = useState(soundChoice(v.delivery.sound));
  const [wait, setWait] = useState(String(v.delivery.translation_wait_s ?? 10));
  const [cool, setCool] = useState(String(v.delivery.cooldown_minutes ?? 15));
  const [vc, setVc] = useState<Record<string, Any>>(
    Object.fromEntries(voices.map((l) => [l, { ...v.voices[l] }])),
  );
  const [nl, setNl] = useState({ lang: "", voice: "", fallback: "" });
  const cur = (l: string): Any => vc[l] ?? { ...v.voices[l] }; // a voice added since this form opened
  const inst: string[] = v.installed_voices || [];
  const toggle = (sev: string, k: string) =>
    setMatrix({
      ...matrix,
      [sev]: matrix[sev].includes(k) ? matrix[sev].filter((x) => x !== k) : [...matrix[sev], k],
    });
  const save = async () => {
    const speak: Record<string, Any> = {};
    for (const [l, x] of Object.entries(vc))
      speak[l] = { voice: x.voice, intro: x.intro, fallback: x.fallback };
    if (nl.lang.trim() && nl.voice && nl.fallback.trim())
      speak[nl.lang.trim()] = { voice: nl.voice, fallback: nl.fallback.trim() };
    await v1("POST", "/api/v1/alerts/settings", {
      body: {
        delivery: {
          notify_language: notifyLang.trim(),
          translation_wait_s: +wait,
          cooldown_minutes: +cool,
        },
        actions: matrix,
        speak,
        sound,
      },
    });
    await reload();
  };
  const plain = inst.filter((x) => !NOVELTY.has(x)),
    odd = inst.filter((x) => NOVELTY.has(x));
  const voiceInput = (value: string, onChange: (v: string) => void, name: string) =>
    inst.length ? (
      <Select
        value={value}
        aria-label={name}
        onChange={(e) => onChange(e.target.value)}
        options={["", ...(inst.includes(value) || !value ? [] : [value]), ...plain]}
        groups={[["More voices", odd]]}
      />
    ) : (
      <Input
        value={value}
        aria-label={name}
        placeholder="Voice name"
        onChange={(e) => onChange(e.target.value)}
      />
    );
  return (
    <Section
      id="al-do"
      title="What happens on an alert"
      description="Tick what each severity does. Every alert also shows on the reading page."
    >
      <div className="m-matrix">
        <Table
          caption="Actions per severity"
          cols={[{ label: "Severity" }, ...kinds.map((k) => ({ label: label(k) }))]}
        >
          {SEVERITIES.map((sev) => (
            <tr key={sev}>
              <td>
                <SevMark sev={sev} />
              </td>
              {kinds.map((k) => (
                <td key={k} className="m-cell-check">
                  <input
                    type="checkbox"
                    className="m-tick"
                    checked={matrix[sev].includes(k)}
                    onChange={() => toggle(sev, k)}
                    aria-label={`${SEV_WORD[sev]}: ${label(k)}`}
                  />
                </td>
              ))}
            </tr>
          ))}
        </Table>
      </div>
      <div className="m-form m-form-3">
        {/* None chosen is a choice too: notifications then show the original words. */}
        <Field
          id="al-nl"
          label="Notifications in"
          hint={
            notifyLang.trim()
              ? "The language notifications use, when its translation arrives in time."
              : "None chosen: notifications show the original words. Choose a language to have them translated, when its translation arrives in time."
          }
        >
          <div className="m-row m-nl">
            <LangPicker
              id="al-nl"
              value={notifyLang}
              onChange={setNotifyLang}
              options={offerLanguages()}
              placeholder="The original words"
            />
            {notifyLang.trim() && (
              <Button size="sm" variant="ghost" onClick={() => setNotifyLang("")}>
                Original words
              </Button>
            )}
          </div>
        </Field>
        <AlertSound value={sound} onChange={setSound} />
      </div>
      <Advanced id="alert-delivery">
        <div className="m-form m-form-3">
          <Field
            id="al-wait"
            label="Wait for translations (s)"
            hint="After that, the alert goes out in the source language."
          >
            <Input
              id="al-wait"
              type="number"
              min={0}
              max={120}
              value={wait}
              onChange={(e) => setWait(e.target.value)}
            />
          </Field>
          <Field
            id="al-cool"
            label="Cooldown (min)"
            hint="Repeats of a rule within this window fold into one alert."
          >
            <Input
              id="al-cool"
              type="number"
              min={1}
              max={1440}
              value={cool}
              onChange={(e) => setCool(e.target.value)}
            />
          </Field>
        </div>
        <h4 className="m-sub-h">Voices for spoken alerts</h4>
        <Table
          caption="Voices"
          cols={[
            { label: "Language", width: "18%" },
            { label: "Voice", width: "160px" },
            { label: "Intro", width: "28%" },
            { label: "Fallback phrase" },
          ]}
        >
          {voices.map((l) => (
            <tr key={l}>
              <td>{langNameEn(l)}</td>
              <td>
                {voiceInput(
                  cur(l).voice,
                  (x) => setVc({ ...vc, [l]: { ...cur(l), voice: x } }),
                  `Voice for ${langNameEn(l)}`,
                )}
              </td>
              <td>
                <Input
                  value={cur(l).intro || ""}
                  lang={l}
                  aria-label={`Intro in ${langNameEn(l)}`}
                  onChange={(e) => setVc({ ...vc, [l]: { ...cur(l), intro: e.target.value } })}
                />
              </td>
              <td>
                <Input
                  value={cur(l).fallback || ""}
                  lang={l}
                  aria-label={`Fallback in ${langNameEn(l)}`}
                  className="m-grow"
                  onChange={(e) => setVc({ ...vc, [l]: { ...cur(l), fallback: e.target.value } })}
                />
              </td>
            </tr>
          ))}
          <tr className="m-add-row">
            <td>
              <LangPicker
                value={nl.lang}
                onChange={(lang) => setNl({ ...nl, lang })}
                options={knownLangs().filter((t) => !voices.includes(t))}
                label="New voice language"
                placeholder="Add a language"
              />
            </td>
            <td>{voiceInput(nl.voice, (x) => setNl({ ...nl, voice: x }), "New voice")}</td>
            <td className="m-muted">–</td>
            <td>
              <Input
                value={nl.fallback}
                placeholder="A fixed phrase in that language, read when no checked translation exists"
                aria-label="New fallback phrase"
                className="m-grow"
                onChange={(e) => setNl({ ...nl, fallback: e.target.value })}
              />
            </td>
          </tr>
        </Table>
        <p className="m-hint">
          System voices (System Settings → Accessibility → Spoken Content) are for local playback
          only. Only translations checked to be in the right language are read aloud; otherwise the
          fixed fallback phrase is.
        </p>
      </Advanced>
      <div className="m-actions">
        <ActButton variant="primary" run={save} done="Alert settings saved">
          Save alert settings
        </ActButton>
        <LinkButton href="#/settings/connections" variant="ghost" icon="send">
          Webhooks and pushes
        </LinkButton>
      </div>
    </Section>
  );
}
