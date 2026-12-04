// The one Keep's dialog (opened by shell/keep.ts): what Wavescribe does with the station, its
// name, the language spoken and the languages it is written in (yours, which it then follows, or
// its own), and, where its kind of radio asks first, the person's tick. Every way in fills the same
// form: an address heard with Hear it, an address, another Wavescribe's station, a frequency on
// the air. Errors and the server's questions stay in the dialog; what was kept is a toast after.
import { useEffect, useRef, useState } from "react";
import { kindWarning } from "../lib/kinds";
import { langNameEn } from "../lib/lang";
import { S } from "../lib/live";
import { useTopics } from "../lib/store";
import {
  ActButton,
  Button,
  Check,
  Field,
  Fold,
  Input,
  LangChips,
  NeedLine,
  Segmented,
  Select,
  cx,
  goToNeed,
  toast,
} from "../components/ui";
import { Icon } from "../components/Icon";
import { needAt } from "../lib/needs";
import { confirmKind } from "../lib/confirmations";
import { type Any, ApiError, v1 } from "../lib/http";
import { knownLangs, readerLang, refreshPage } from "../manage/api";
import { Refusal } from "../manage/Refusal";
import { refused } from "../manage/refusals";
import { addedToast, keptToast } from "../manage/added";
import { FollowWord, HOME_LINE, HomeChoiceEdit, saveHome, useHome } from "../manage/home";
import { SpokenField } from "../manage/SpokenField";
import { spokenFields } from "../manage/spokenLang";
import { MODE_HINT, primaryTargets } from "../manage/Stations";
import { stationName } from "../manage/drafts";
import { ADDRESS_LONG_ADD, STATION_NAME_MAX, addressLong } from "../lib/limits";
import { type ModelsView, keepNeeds, keepNeedsLine, needsLicence, roomForAll } from "../lib/models";
import {
  type Does,
  type HomeChoice,
  asks,
  choiceAfter,
  homeLangs,
  homeOnAdd,
  keepFields,
  modeAfter,
  newStationFields,
  sameAsHome,
  startMode,
  startTargets,
  waits,
} from "../lib/homeLanguage";
import { fmtMhz, keepVia } from "../radio/words";
import { tellKeptMove } from "../radio/keptMove";
import { ListenTick } from "../radio/need";
import { K, type KeepRequest, closeKeep } from "./keep";
import {
  type KeepMark,
  type KeptStation,
  isHls,
  keepMissing,
  keepSays,
  keptOnAir,
  retuneAsk,
  siteOf,
  streamFields,
  whereWords,
} from "./keepWords";
import "../manage/manage.css";
import "./keep.css";

/** The form's start: what the way in already knows. */
interface Pre {
  name: string;
  language: string;
  translate_to?: string[];
  /** Detected by listening: said beside the language. */
  detected?: boolean;
  /** An internet station's address (for its sound fields and language check). */
  url?: string;
  hls?: boolean;
  /** Another Wavescribe's station. */
  follow?: Any;
  mark?: KeepMark;
  /** A line under the title: the address, what the check heard, what following means. */
  line?: string;
}

export function KeepHost() {
  useTopics("keep");
  const req = K.req;
  const box = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const d = box.current;
    if (!d) return;
    if (req && !d.open) d.showModal();
    if (!req && d.open) d.close();
  }, [req?.n]);
  return (
    <dialog
      ref={box}
      className="keep"
      aria-labelledby="keep-h"
      onClose={closeKeep}
      onPointerDown={(e) => {
        if (e.target === box.current) closeKeep();
      }}
    >
      {req && <Opening key={req.n} req={req} />}
    </dialog>
  );
}

/** The stations view (the default language, the languages known) and the home's languages, then
 * what the way in knows; an address not played yet is checked first. */
function Opening({ req }: { req: KeepRequest }) {
  const { loaded } = useHome();
  const [view, setView] = useState<Any | null>(null);
  const [pre, setPre] = useState<Pre | null>(null);
  const [trouble, setTrouble] = useState<{ text: string; why?: string; anyway?: Pre } | null>(null);
  const s = req.source;
  // The stations' defaults: the language a new one is in.
  useEffect(() => {
    v1("GET", "/api/v1/stations")
      .then(setView)
      .catch(() => setView({ stations: [], defaults: {} }));
  }, []);
  useEffect(() => {
    if (!view) return;
    const byDefault = view.defaults?.language || "";
    if ("mark" in s) {
      setPre({ name: s.mark.name || "", language: s.mark.language || byDefault, mark: s.mark });
    } else if ("follow" in s) {
      const f = s.follow;
      setPre({
        name: f.name,
        language: f.language || byDefault,
        translate_to: f.translate_to,
        follow: {
          remote: f.url.trim().replace(/\/$/, ""),
          remote_station: f.station,
          ...(f.token?.trim() ? { remote_token: f.token.trim() } : {}),
        },
        line: `Text from ${f.node}; no audio crosses. This machine's rules and translations apply.`,
      });
    } else if ("trial" in s) {
      v1("GET", "/api/v1/hear/{id}", { params: { id: s.trial } })
        .then((r) =>
          setPre({
            name: r.trial.name || "",
            language: byDefault,
            url: r.trial.url ?? "",
            line: r.trial.url ?? "",
          }),
        )
        .catch((e) =>
          setTrouble({ text: `Couldn't find what was heard: ${(e as Error).message}` }),
        );
    } else {
      const url = s.address.trim();
      const known: Pre = {
        name: s.name || "",
        language: s.language || byDefault,
        detected: s.detected,
        url,
        hls: s.hls,
        line: url,
      };
      if (s.checked) setPre(known);
      else if (addressLong(url)) setTrouble({ text: ADDRESS_LONG_ADD, anyway: known });
      else {
        v1("POST", "/api/v1/probe", { body: { url, detect: false } })
          .then((r: Any) => {
            const p = r.probe;
            if (!p.ok) {
              setTrouble({
                text: "Couldn't play this address. Check it's a stream link (often ending .mp3, .aac or .m3u8), or search the directory instead.",
                why: p.error,
                anyway: known,
              });
              return;
            }
            setPre({
              ...known,
              name: known.name || p.title || "",
              hls: p.is_hls,
              line: playsLine(url, p),
            });
          })
          .catch((e) =>
            setTrouble({ text: `Couldn't check it: ${(e as Error).message}`, anyway: known }),
          );
      }
    }
  }, [view]);
  const where = whereWords(s, "mark" in s ? fmtMhz(s.mark.mhz, s.mark.mode) : "");
  const sub = "trial" in s && pre?.url ? `On the internet · ${siteOf(pre.url)}` : where;
  return (
    <div className="keep-box">
      <div className="keep-head">
        <div className="keep-titles">
          <h2 id="keep-h" className="keep-title">
            Add as a station
          </h2>
          <p className="keep-sub">{sub}</p>
        </div>
        <Button
          size="sm"
          variant="ghost"
          icon="close"
          aria-label="Close without adding it"
          onClick={closeKeep}
        />
      </div>
      {trouble ? (
        <div className="keep-body">
          <div className="m-trouble keep-trouble" role="alert">
            <p>{trouble.text}</p>
            {trouble.why && (
              <details className="m-why">
                <summary>Details</summary>
                <p className="mono">{trouble.why}</p>
              </details>
            )}
          </div>
          <div className="m-actions">
            {trouble.anyway && (
              <Button
                variant="secondary"
                onClick={() => {
                  setPre(trouble.anyway!);
                  setTrouble(null);
                }}
              >
                Add it anyway
              </Button>
            )}
            <Button variant="ghost" onClick={closeKeep}>
              Cancel
            </Button>
          </div>
        </div>
      ) : !pre || !loaded || !view ? (
        <p className="keep-body m-hint" role="status">
          {"address" in s && !s.checked ? "Checking that it plays…" : "Loading…"}
        </p>
      ) : (
        <KeepForm pre={pre} view={view} req={req} />
      )}
    </div>
  );
}

/** "Plays: MP3 128 kbit/s · “Morning show”", what the check heard. */
function playsLine(url: string, p: Any): string {
  const what = [
    `${p.codec || "audio"}${p.bitrate_kbps ? ` ${p.bitrate_kbps} kbit/s` : ""}`,
    p.title && `“${p.title}”`,
  ]
    .filter(Boolean)
    .join(" · ");
  return `${url} · plays: ${what}`;
}

function KeepForm({ pre, view, req }: { pre: Pre; view: Any; req: KeepRequest }) {
  const stations: Any[] = view.stations || [];
  const mark = pre.mark;
  const [name, setName] = useState(stationName(pre.name));
  const [lang, setLang] = useState(pre.language);
  const [langs, setLangs] = useState<string[]>([]);
  // The home's language, never picked for the person: while it was never chosen, nothing is
  // preselected and what is chosen here becomes it (None included); None keeps a station on its
  // original words.
  const { home } = useHome();
  const asking = asks(home);
  const [targets, setTargets] = useState<string[]>(() =>
    asking ? [] : pre.translate_to || startTargets(home, primaryTargets(stations).slice(0, 2)),
  );
  const [none, setNone] = useState(false);
  // Another Wavescribe's station sends text, no sound: there is nothing to hear, so no "Sound only".
  const follow = !!pre.follow;
  // where voice is single sideband, listening only first: text there would be made of noise
  const [does, setDoesNow] = useState<string>(mark?.voice ? "listen" : startMode(home));
  const setDoes = (d: string) => {
    setDoesNow(d);
    setNone(choiceAfter({ langs: targets, none }, d as Does).none);
  };
  const choose = (c: HomeChoice) => {
    setDoesNow(modeAfter(does as Does, { langs: targets, none }, c));
    setTargets(c.langs);
    setNone(c.none);
  };
  const intoShown = does === "translate" || asking;
  // Back to your languages: with None, that is transcribing.
  const useYours = () => {
    setTargets(homeLangs(home));
    if (home?.state === "none") setDoesNow("transcribe");
  };
  const unanswered = waits(home, does as Does, { langs: targets, none });
  const [prio, setPrio] = useState("5");
  const [start, setStart] = useState(true);
  const [ok, setOk] = useState(false);
  // the sentence to tick while listening to its kind isn't confirmed: the server's, as the mark
  // carries it or as the server names it when it asks
  const [says, setSays] = useState<string | null>(mark?.asks ?? null),
    tick = !!says;
  // the kind it asks about: the one the server named when it asked, else the mark's own
  const [asksKind, setAsksKind] = useState<string | null>(null);
  /** The tick given: its kind is confirmed for listening by its own call, before the station
   * is made (making one never confirms a kind). */
  const confirmTicked = async () => {
    if (!mark || !tick || !ok) return;
    await confirmKind(asksKind ?? mark.privacy, "listen");
  };
  // What it would download first to be written down, from the server's own list and sizes.
  const [models, setModels] = useState<ModelsView | null>(null);
  // The server's question (a receiver's move would leave stations out: their names) or its
  // refusal, in the dialog.
  const [ask, setAsk] = useState<{ question: string; stops: string[]; yes: string } | null>(null);
  // On the air: the receiver it is kept on and its kind of signal, as given unless changed under
  // Details ("" is the band's usual).
  const [device, setDevice] = useState(mark?.device || "");
  const [mode, setMode] = useState("");
  const rxs = mark?.receivers || [];
  const other = rxs.find((r) => r.id !== device && device !== "any")?.id || null;
  const [trouble, setTrouble] = useState<string | null>(null);
  // A frequency only listened to needs no language, unless the server has none to go by.
  const [needLang, setNeedLang] = useState(false);
  const langShown = !mark || does !== "listen" || needLang;
  const first = useRef<HTMLInputElement>(null);
  useEffect(() => {
    first.current?.focus();
  }, []);
  // The question takes the focus while it is asked, and gives it back to Keep after.
  const box = useRef<HTMLFormElement>(null);
  const asked = useRef(false);
  useEffect(() => {
    if (!ask && !asked.current) return; // as it opens, the name has the focus
    asked.current = true;
    box.current
      ?.querySelector<HTMLElement>(ask ? ".keep-ask button" : ".keep-actions button")
      ?.focus();
  }, [!!ask]);
  // Kept to be written down even before a speech model is here (Sound only is a choice, never a
  // fallback): the line under the choice says what it waits for, and keeping starts it. Another
  // Wavescribe's station is written down there, so nothing is downloaded for it here.
  useEffect(() => {
    if (!follow)
      v1("GET", "/api/v1/models")
        .then((m) => setModels(m as unknown as ModelsView))
        .catch(() => {});
  }, []);
  const writes = !follow && does !== "listen";
  // What it still needs, said where it is asked: Keep is never greyed out for want of an answer.
  const missing = keepMissing({
    name: !mark && !name.trim(),
    lang: langShown && !lang.trim(),
    into: unanswered,
    tick: tick && !ok,
    receiver: !!mark && !device,
  });
  const [told, setTold] = useState(false);
  const [loose, setLoose] = useState<string | null>(null);
  const press = async () => {
    if (missing.length) {
      setTold(true);
      setLoose(goToNeed(missing[0].id) ? null : missing[0].say);
      return;
    }
    setLoose(null);
    await keep(false);
  };
  const needLine =
    models && writes
      ? keepNeedsLine(
          keepNeeds(models, lang, does === "translate"),
          lang ? langNameEn(lang) : "its language",
        )
      : null;
  /** After keeping: the downloads the line named, for the language it was kept in, from the
   * server's list as it is now; one waiting for its licence, or for room, starts from Settings →
   * Languages instead. Never stands in the way of the keep. */
  const startNeeded = async (language: string) => {
    try {
      const m = (await v1("GET", "/api/v1/models")) as unknown as ModelsView;
      const go = keepNeeds(m, language, does === "translate").missing.filter(
        (e) => !needsLicence(e),
      );
      if (!roomForAll(go)[0]) return;
      for (const e of go)
        if (m.downloads?.[e.id]?.state !== "running")
          await v1("POST", "/api/v1/models/{id}/fetch", { params: { id: e.id } });
    } catch {
      /* Read's notice says what waits, with Retry */
    }
  };

  // `wait`: added on any receiver, nothing moved: it waits, saying so, until one is there
  const keep = async (retune = false, wait = false) => {
    setTrouble(null);
    try {
      // Asked once: what was chosen becomes the home's before the station is kept.
      const home_ = homeOnAdd(home, { langs: targets, none });
      if (home_) await saveHome(home_);
      // Its own languages only where they aren't yours: else it follows yours.
      const fields = {
        ...(langShown || lang.trim() ? spokenFields(lang, langs) : {}),
        ...newStationFields(home, does as Does, { langs: targets, none }),
      };
      let made: KeptStation, said: { text: string; bad: boolean };
      await confirmTicked();
      if (mark?.live) {
        // What is tuned by hand there, as it is tuned. Its kind's tick was given when it was
        // tuned; a station made wider may be of another kind, which the server then asks to
        // confirm (`acknowledge`), and the tick given here confirms it before the next try.
        made = (await v1("POST", "/api/v1/radio/hand/{id}/station", {
          params: { id: mark.live },
          body: {
            ...keepFields(home, does as Does, { langs: targets, none }),
            ...(langShown || lang.trim() ? spokenFields(lang, langs) : {}),
            name: name.trim() || undefined,
            retune,
          },
        })) as unknown as KeptStation;
        said = addedToast(made, keptOnAir(made, does === "listen"));
      } else if (mark) {
        const chosen = !wait && device === mark.device ? (mark.cover ?? null) : null;
        made = await keepVia(
          async (d) =>
            (await v1("POST", "/api/v1/radio/tune", {
              body: {
                device: d,
                mhz: mark.mhz,
                mode: mode || mark.mode || undefined,
                name: name.trim() || undefined,
                retune,
                ...fields,
              },
            })) as unknown as KeptStation,
          wait ? "any" : device,
          chosen,
        );
        said = addedToast(made, keptOnAir(made, does === "listen"));
      } else {
        const sound = pre.follow || streamFields(pre.url!, pre.hls ?? isHls(pre.url!));
        const station = { ...sound, name: name.trim(), priority: +prio, start, ...fields };
        made = (await v1("POST", "/api/v1/stations", { body: station })) as unknown as KeptStation;
        said = addedToast(made, `${made.name} added${start ? " and starting" : ""}`);
      }
      // Closed first, so the caller's own focus (onKept) wins over the opener's.
      closeKeep();
      // a receiver lent there kept as its place: Radio's line says what that stopped, with Undo
      tellKeptMove(made);
      const theirs = req.opts.onKept?.(made);
      const shown = keptToast(made, said, theirs);
      toast(shown.text, shown.bad);
      if (writes && models) await startNeeded(made.language || lang);
      await refreshPage();
    } catch (e) {
      const no = e instanceof ApiError ? refused(e.message, e.data) : refused((e as Error).message);
      const again = retuneAsk(no, retune);
      setAsk(again);
      if (again) return;
      if (no.code === "acknowledge") {
        const d = e instanceof ApiError ? (e.data as Any) : null;
        const kind = d?.kind ?? d?.privacy;
        setAsksKind(typeof kind === "string" ? kind : null);
        setSays(no.says ?? says);
        setOk(false);
        setTrouble(no.text);
      } else if (no.code === "language") {
        setNeedLang(true);
        setTrouble(no.text);
      } else setTrouble(no.text);
    }
  };

  return (
    <form ref={box} className="keep-body" onSubmit={(e) => e.preventDefault()}>
      {pre.line && <p className={cx("m-hint keep-line", pre.url && "mono")}>{pre.line}</p>}
      {mark?.about && <p className="m-hint keep-line">{mark.about}</p>}
      <div className="m-mode">
        <Segmented
          label="What Wavescribe does with this station"
          value={does}
          onChange={setDoes}
          options={[
            ...(follow ? [] : [{ value: "listen", label: "Sound only" }]),
            { value: "transcribe", label: "Transcribe" },
            { value: "translate", label: "Transcribe and translate" },
          ]}
        />
        <p className="m-hint">{MODE_HINT[does]}</p>
        {needLine && <p className="m-hint keep-needs">{needLine}</p>}
      </div>
      <div className="m-form keep-form">
        <Field
          id="keep-name"
          need={needAt(missing, "keep-name")}
          told={told}
          label="Name"
          hint={
            mark
              ? mark.mode === "wfm"
                ? "Optional: an FM station names itself from RDS."
                : "Optional: a channel label."
              : "How it's shown on the reading page."
          }
        >
          <Input
            ref={first}
            id="keep-name"
            aria-invalid={told && !!needAt(missing, "keep-name")}
            value={name}
            maxLength={STATION_NAME_MAX}
            placeholder={mark ? mark.name || `${fmtMhz(mark.mhz, mark.mode)} MHz` : "Station name"}
            onChange={(e) => setName(e.target.value)}
          />
        </Field>
        {langShown && (
          <SpokenField
            id="keep-lang"
            lang={lang}
            onLang={setLang}
            langs={langs}
            onLangs={setLangs}
            known={knownLangs(stations)}
            need={needAt(missing, "keep-lang")}
            told={told}
            autoNote={mark?.auto}
            named={
              pre.detected && lang === pre.language ? `Detected: ${langNameEn(lang)}` : undefined
            }
          />
        )}
        {intoShown &&
          (asking ? (
            <Field
              label="Translate into"
              wide
              hint={HOME_LINE}
              need={needAt(missing, "keep-into")}
              told={told}
            >
              <HomeChoiceEdit value={{ langs: targets, none }} onChange={choose} spoken={lang} />
            </Field>
          ) : (
            <Field
              label="Translate into"
              hint={
                home ? (
                  <FollowWord
                    home={home}
                    follows={sameAsHome(home, "translate", targets)}
                    onUse={useYours}
                  />
                ) : (
                  "Continuously, as the station speaks."
                )
              }
            >
              <LangChips
                value={targets}
                onChange={setTargets}
                known={knownLangs(stations)}
                offer={readerLang(lang)}
                label="Add a translation language"
              />
            </Field>
          ))}
      </div>
      {/* What a newcomer needn't decide: the use first, the enthusiast's detail folded away. */}
      {((!mark && does !== "listen") ||
        (mark && !mark.live && (rxs.length > 1 || mark.bandMode !== undefined))) && (
        <Fold id="keep-details" summary="Details" className="keep-details">
          <div className="m-form keep-form">
            {!mark && does !== "listen" && (
              <Field
                id="keep-prio"
                label="Transcribe first when busy"
                hint="1 goes first: when the Mac falls behind, lower numbers are written down and translated first."
              >
                <Input
                  id="keep-prio"
                  type="number"
                  min={1}
                  max={99}
                  value={prio}
                  onChange={(e) => setPrio(e.target.value)}
                  className="input-short"
                />
              </Field>
            )}
            {mark && (
              <Field
                id="keep-mode"
                label="Kind of signal"
                hint="How the signal carries sound (demodulation). The band usually tells; change it only if the sound is garbled."
              >
                <Select
                  id="keep-mode"
                  value={mode}
                  onChange={(e) => setMode(e.target.value)}
                  options={[
                    [
                      "",
                      mark.bandMode
                        ? `Usual for the band (${mark.bandMode.toUpperCase()})`
                        : "Usual for the band",
                    ],
                    ["wfm", "FM broadcast (wide FM)"],
                    ["nfm", "Two-way radio (narrow FM): walkie-talkies, boats, amateurs"],
                    ["am", "AM: aircraft, medium wave"],
                  ]}
                />
              </Field>
            )}
            {mark && rxs.length > 1 && (
              <Field
                id="keep-rx"
                need={needAt(missing, "keep-rx")}
                told={told}
                label="Receiver"
                hint={
                  rxs.find((r) => r.id === device)?.moves
                    ? `Moves receiver ${device.toUpperCase()} to ${fmtMhz(mark.mhz, mode || mark.mode)} MHz.`
                    : "The receiver that tunes it."
                }
              >
                <Select
                  id="keep-rx"
                  value={device}
                  onChange={(e) => {
                    setDevice(e.target.value);
                    setAsk(null);
                    setTrouble(null);
                  }}
                  options={rxs.map((r) => [r.id, r.label])}
                />
              </Field>
            )}
          </div>
        </Fold>
      )}
      {mark && tick && (
        <div
          className={cx("keep-tick", needAt(missing, "keep-tick") && "is-needed")}
          data-need={needAt(missing, "keep-tick") ? "keep-tick" : undefined}
        >
          <ListenTick
            id="keep-tick"
            says={says ?? ""}
            warning={kindWarning(S.kindNames, mark.privacy)}
            checked={ok}
            onChange={setOk}
          />
          {needAt(missing, "keep-tick") && (
            <NeedLine need={needAt(missing, "keep-tick")!} told={told} />
          )}
        </div>
      )}
      {mark?.kept && <p className="m-hint keep-kept">{mark.kept}</p>}
      {mark?.already && (
        <p className="m-line keep-already" role="status">
          {mark.already}
        </p>
      )}
      <div role="alert">
        {trouble && (
          <Refusal raw={trouble}>
            {other && !ask && (
              <Button
                size="sm"
                variant="secondary"
                onClick={() => {
                  setDevice(other);
                  setTrouble(null);
                }}
              >
                Use receiver {other.toUpperCase()}
              </Button>
            )}
          </Refusal>
        )}
      </div>
      {mark?.voice && !mark.already && <p className="m-hint keep-voice">{mark.voice}</p>}
      <p className="keep-says" aria-live="polite">
        {keepSays({
          does,
          follow,
          spoken: lang && lang !== "auto" ? langNameEn(lang) : "",
          detect: lang === "auto",
          into: none ? [] : targets.map(langNameEn),
          none,
        })}
      </p>
      {ask ? (
        <div className="m-panel keep-ask" role="alert">
          <p className="m-line">{ask.question}</p>
          <div className="m-actions">
            <ActButton variant="primary" run={() => keep(true)}>
              {ask.yes}
            </ActButton>
            {mark && !mark.live && (
              <ActButton variant="secondary" run={() => keep(false, true)}>
                Add it to wait for a receiver
              </ActButton>
            )}
            <Button variant="ghost" onClick={() => setAsk(null)}>
              Cancel
            </Button>
          </div>
        </div>
      ) : (
        !mark?.already && (
          <div className="m-actions keep-actions">
            <ActButton
              type="submit"
              variant="primary"
              icon="plus"
              aria-describedby={told && missing.length ? `${missing[0].id}-need` : undefined}
              run={press}
            >
              Add as a station
            </ActButton>
            {!mark && (
              <Check checked={start} onChange={setStart}>
                Start now
              </Check>
            )}
            <Button variant="ghost" onClick={closeKeep}>
              Cancel
            </Button>
          </div>
        )
      )}
      {loose && missing.length > 0 && (
        <p className="need-line is-told" role="alert">
          <Icon name="warn" size={14} />
          <span>{missing[0].say}</span>
        </p>
      )}
      {mark?.note && !ask && !mark.already && <p className="m-hint keep-note">{mark.note}</p>}
    </form>
  );
}
