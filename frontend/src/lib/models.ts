// What this Wavescribe still has to download before its stations can be written down, from
// /api/manage/models (src/wavescribe/admin.py, models_view).
import type { Station } from "./types";

/** A station that should be written down but has no speech model downloaded yet: it plays,
 * without text, until one arrives (the server plans no model for it meanwhile). */
export const noText = (st: Station | undefined): boolean =>
  !!st && st.transcribe && !st.asr_model && st.kind !== "remote" && st.available && !st.disabled;

/** Whether Read's banner asks for the speech models: on the Wavescribe machine, the one that can
 * download them, while a station that should be written down waits for one. With no station at
 * all, or only stations listened to, there is nothing to ask for. */
export const asksForModels = (stations: readonly Station[], manage: boolean): boolean =>
  manage && stations.some(noText);

export interface ModelEntry {
  id: string;
  /** How the page names it and what it does, from models.toml; empty for a model added from the
   * catalogue or your own, which the page shows by its id. */
  name?: string;
  summary?: string;
  capability: string;
  /** The language tags it speaks ("*" for any), as models.toml gives them. */
  languages?: string[];
  /** How it runs (models.toml), and, downloaded, whether it can be the speech model of a station
   * whose language is detected ("auto"; asr/language.py, detects_languages). */
  backend?: string;
  detects_languages?: boolean;
  /** Whether it fits this machine's memory (catalog/models.py, fit). */
  fit?: { level: string };
  installed: boolean;
  size_gb: number | null;
  tier: string;
  license?: string;
  accepted: boolean;
  in_use: string[];
  /** Not installed: how much of it an earlier download kept (Continue goes on from there), the
   * bytes still to download, the library's part-files no download continues, the free space on
   * its disk, and which disk. */
  have_bytes?: number | null;
  left_bytes?: number | null;
  cut_bytes?: number | null;
  free_bytes?: number | null;
  disk?: string | null;
  license_url?: string | null;
  /** Why it failed to load in this run. */
  error?: string | null;
  /** Downloaded once but not whole on disk now (a file missing or cut short), in the server's
   * words, a fragment like "model.safetensors is cut short"; it is then not installed. */
  damaged?: string | null;
}

export interface ModelsView {
  models: ModelEntry[];
  chains: Record<string, string[]>;
  /** What the person's choices need, by job: a speech model per language written down, and
   * `translation` only once a language was chosen to translate into (the home's, or a
   * station's). */
  recommended: Record<string, { id: string; why: string }[]>;
  /** What no choice needs yet but may be wanted: `translation` while nothing is translated. */
  optional?: Record<string, { id: string; why: string }[]>;
  /** The model that writes summaries, answers questions and reads the rules described in words;
   * null when none fits this machine. */
  llm?: string | null;
  downloads?: Record<string, DownloadJob>;
}

/** What a model is for, in the words the page uses. */
export const NEED_LABEL: Record<string, string> = {
  vad: "Speech detection",
  gate: "Music filter",
  translation: "Translation",
};

export interface Need {
  /** "vad", "gate", "translation", or the language tags that share this speech model */
  what: string[];
  entry: ModelEntry;
}

/** The first choice for each job that has nothing installed yet: the speech detector every
 * written-down station needs, the music filter, a speech model for each station language and
 * a translator once one is recommended. The server recommends models per language, and for
 * translation only when a language was chosen to translate into; the detector and the filter
 * are the first in their order, as the server would pick them. */
export function neededModels(m: ModelsView): Need[] {
  const byId = new Map(m.models.map((e) => [e.id, e]));
  const has = (cap: string) => m.models.some((e) => e.capability === cap && e.installed);
  const out = new Map<string, Need>();
  const want = (what: string, id: string | undefined) => {
    const entry = id ? byId.get(id) : undefined;
    if (!entry || entry.installed) return;
    const need = out.get(entry.id);
    if (need) need.what.push(what);
    else out.set(entry.id, { what: [what], entry });
  };
  if (!has("vad")) want("vad", m.chains.vad?.[0]);
  if (!has("gate")) want("gate", m.chains.gate?.[0]);
  for (const [lang, list] of Object.entries(m.recommended)) {
    if (lang === "translation" || list.some((r) => byId.get(r.id)?.installed)) continue;
    want(lang, list[0]?.id);
  }
  const tr = m.recommended.translation || [];
  if (!tr.some((r) => byId.get(r.id)?.installed)) want("translation", tr[0]?.id);
  return [...out.values()];
}

/** The download offered as optional while nothing chosen needs a translator (the server's
 * `optional.translation`), and what it is for: the model that writes, for translations,
 * summaries and questions (or summaries and questions alone, when a translator that only
 * translates is installed), else the first translator that fits. Null when a translator is
 * recommended (Download what's missing has it), or there is nothing more to offer. */
export function optionalOffer(m: ModelsView): { entry: ModelEntry; uses: string } | null {
  const picks = m.optional?.translation || [];
  if (!picks.length) return null;
  const byId = new Map(m.models.map((e) => [e.id, e]));
  const translates = picks.some((p) => byId.get(p.id)?.installed);
  const writer = m.llm ? byId.get(m.llm) : undefined;
  if (writer && !writer.installed) {
    return {
      entry: writer,
      uses: translates
        ? "For summaries and questions"
        : "For translations, summaries and questions",
    };
  }
  if (translates || writer) return null;
  const first = byId.get(picks[0].id);
  return first && !first.installed ? { entry: first, uses: "For translations" } : null;
}

/** A speech model some stations wait for: the languages of theirs it is for, and its size. */
export interface Awaited {
  id: string;
  languages: string[];
  gb: number | null;
}

/** The speech models the stations in `languages` wait for (each station's own language tag), in
 * the order the languages come; a language no missing model is for is left out. */
export function awaitedModels(languages: string[], needs: Need[]): Awaited[] {
  const out = new Map<string, Awaited>();
  for (const lang of languages) {
    const need = needs.find((n) => n.what.includes(lang));
    if (!need) continue;
    const have = out.get(need.entry.id);
    if (!have)
      out.set(need.entry.id, { id: need.entry.id, languages: [lang], gb: need.entry.size_gb });
    else if (!have.languages.includes(lang)) have.languages.push(lang);
  }
  return [...out.values()];
}

/** Whether a model speaks `language`, as the server decides it (registry.py, supports): any
 * language for "*", else its tag or the tag's first part ("pt" for "pt-PT"), in any case. */
export function speaks(e: { languages?: string[] }, language: string): boolean {
  const tags = (e.languages || []).map((t) => t.toLowerCase());
  if (tags.includes("*")) return true;
  const lang = language.toLowerCase();
  return tags.includes(lang) || tags.includes(lang.split("-", 1)[0]);
}

/** Whether a speech model can be the one of a station whose language is detected ("auto"): as the
 * server tells it once the model is here (detects_languages); before, by what that test looks for,
 * a Whisper that knows more than one language (asr/language.py, can_detect). */
export const tellsLanguages = (e: ModelEntry): boolean =>
  e.capability === "asr" &&
  (e.installed
    ? !!e.detects_languages
    : e.backend === "mlx-audio" && /whisper/i.test(e.id) && (e.languages || []).length > 1);

/** The languages said at the first start to be spoken on the radio (GET /setup/languages'
 * on_air), each with the speech model it gets: the first in the order that speaks it and fits
 * this machine, as for a station kept in it (keepNeeds). Only those no station speaks yet: the
 * stations' own come in `recommended`. `entry` null: no model here speaks it. "auto" (not known
 * yet) is left out: nothing can be named for it. */
export function onAirSpeech(
  m: ModelsView,
  onAir: string[],
): { lang: string; entry: ModelEntry | null }[] {
  const byId = new Map(m.models.map((e) => [e.id, e]));
  const covered = new Set(Object.keys(m.recommended));
  return [...new Set(onAir)]
    .filter((l) => l && l !== "auto" && !covered.has(l))
    .map((lang) => {
      const fit = (m.chains.asr || [])
        .map((id) => byId.get(id))
        .filter(
          (e): e is ModelEntry =>
            !!e && e.capability === "asr" && speaks(e, lang) && e.fit?.level !== "too_big",
        );
      return { lang, entry: fit.find((e) => e.installed) || fit[0] || null };
    });
}

/** What keeping a station to write down needs that isn't downloaded, before it is kept: the speech
 * detector and the music filter while none is installed, the first speech model in the order that
 * speaks `language` and fits this machine (as the server recommends one, catalog/models.py; for
 * "auto", detected, the first that tells languages apart), and a translator when it is translated and none
 * is installed. Keeping starts the downloads `missing` lists, for the language it is kept in.
 * `speech`, `translator`: that model is among them. `unspoken`: no model here speaks the language.
 * `unknown`: the language isn't given yet, so its speech model can't be named or counted; `later`:
 * and none is installed, so one will download once it is known. `detect`: the language is "auto". */
export interface KeepNeeds {
  missing: ModelEntry[];
  speech: boolean;
  translator: boolean;
  unspoken: boolean;
  unknown: boolean;
  later: boolean;
  detect: boolean;
}
export function keepNeeds(m: ModelsView, language: string, translate: boolean): KeepNeeds {
  const byId = new Map(m.models.map((e) => [e.id, e]));
  const has = (cap: string) => m.models.some((e) => e.capability === cap && e.installed);
  const missing: ModelEntry[] = [];
  const want = (id: string | undefined) => {
    const e = id ? byId.get(id) : undefined;
    if (e && !e.installed && !missing.includes(e)) missing.push(e);
    return !!e && !e.installed;
  };
  if (!has("vad")) want(m.chains.vad?.[0]);
  if (!has("gate")) want(m.chains.gate?.[0]);
  const lang = language.trim();
  const unknown = !lang;
  let speech = false,
    unspoken = false;
  if (!unknown) {
    const fit = (m.chains.asr || [])
      .map((id) => byId.get(id))
      .filter(
        (e): e is ModelEntry =>
          !!e &&
          e.capability === "asr" &&
          (lang === "auto" ? tellsLanguages(e) : speaks(e, lang)) &&
          e.fit?.level !== "too_big",
      );
    if (!fit.length) unspoken = true;
    else if (!fit.some((e) => e.installed)) speech = want(fit[0].id);
  }
  let translator = false;
  if (translate) {
    const picks = [...(m.recommended.translation || []), ...(m.optional?.translation || [])];
    if (!picks.some((p) => byId.get(p.id)?.installed)) translator = want(picks[0]?.id);
  }
  return {
    missing,
    speech,
    translator,
    unspoken,
    unknown,
    later: unknown && !has("asr"),
    detect: lang === "auto",
  };
}

/** The one line under Keep's choice while what it keeps can't be written down yet: what it waits
 * for, the size the server gives, and that keeping starts the download; or why it can't start
 * (a licence to accept, no room, no model for the language). Null when nothing is missing. A size
 * is only ever given for what it counts: before the language spoken is given, the speech model
 * is named without one (the translator, known already, keeps its own). */
export function keepNeedsLine(n: KeepNeeds, languageName: string): string | null {
  if (n.unspoken) {
    const which = n.detect ? "tells languages apart" : `speaks ${languageName}`;
    return `No speech model here ${which} yet: it plays without text until one is added under Settings → Languages.`;
  }
  if (!n.missing.length && !n.later) return null;
  const bytes = (es: ModelEntry[]) =>
    es.reduce((sum, e) => sum + (e.left_bytes ?? (e.size_gb || 0) * 1e9), 0);
  const sized = (es: ModelEntry[]) => (bytes(es) >= 1e8 ? sizeText(bytes(es)) : null);
  const asks = n.missing.find(needsLicence);
  const [fits, room] = roomForAll(n.missing);
  const blocked = asks
    ? `${modelName(asks)} asks you to accept its licence first, under Settings → Languages; until then it plays without text.`
    : fits
      ? null
      : room;
  if (n.later) {
    const tr = n.translator ? n.missing.find((e) => e.capability === "translate") : undefined;
    const trSize = tr && sized([tr]);
    const what = `Its words appear once the speech model for its language has downloaded${tr ? `, and their translation once the translator${trSize ? ` (${trSize})` : ""} has` : ""}`;
    if (blocked) return `${what}. ${blocked}`;
    return tr
      ? `${what}: both start when you add it, and the speech model's size shows once you give the language spoken.`
      : `${what}: it starts when you add it, and its size shows once you give the language spoken.`;
  }
  const what =
    n.speech && n.translator
      ? "Its words appear once the speech model has downloaded, and their translation once the translator has"
      : n.speech
        ? "Its words appear once the speech model has downloaded"
        : n.translator
          ? "Its translation appears once the translator has downloaded"
          : "Its words appear once the speech detector has downloaded";
  if (blocked) return `${what}. ${blocked}`;
  const size = sized(n.missing);
  return `${what}: ${size ? `${size}${n.speech && n.translator ? " in all" : ""}, ` : ""}started when you add it.`;
}

/** Whether a model can be downloaded with one click, or needs its licence accepted first. */
export const needsLicence = (e: ModelEntry) =>
  (e.tier === "opt-in" || e.tier === "restricted") && !e.accepted;

/** How the page names a model: its name from the registry, else its id (`id` when the model
 * isn't in the list at all, as a download of one just removed). */
export const modelName = (e: { id: string; name?: string } | undefined, id = ""): string =>
  e?.name || e?.id || id;

/** A model's download size as the page says it everywhere (sizeText), or null when not known. */
export const modelSize = (e: { size_gb: number | null }): string | null =>
  e.size_gb != null ? sizeText(e.size_gb * 1e9) : null;

/** The line that leads a model's row: what it does for the person, and its size. A model with no
 * summary (added from the catalogue, or your own) says `languages` instead. */
export function leadText(e: ModelEntry, languages: string): string {
  return `${e.summary || languages} · ${modelSize(e) ?? "size unknown"}`;
}

export type FitTone = "good" | "warn" | "muted";
/** Whether a model fits this machine's memory, in words a person uses; the numbers are under
 * the row's Details (memoryText). */
export const FIT_WORDS: Record<string, [string, FitTone]> = {
  good: ["Fits this Mac", "good"],
  tight: ["Fits, but tight with the others", "warn"],
  too_big: ["Too big for this Mac", "warn"],
  unknown: ["Size unknown", "muted"],
};
export const fitWords = (level: string | undefined): [string, FitTone] =>
  FIT_WORDS[level ?? "unknown"] || FIT_WORDS.unknown;

/** A model's fit in numbers (catalog/models.py, fit): what it needs of the memory models can use. */
export function memoryText(fit: { need_gb: number | null; available_gb: number }): string {
  if (fit.need_gb == null) return "Size unknown until it's downloaded or looked up";
  return `Needs about ${fit.need_gb.toFixed(1)} GB of the ${fit.available_gb.toFixed(1)} GB models can use on this Mac`;
}

/** A licence's id as a person reads it: SPDX's prefix for a licence of its own ("LicenseRef-Gemma")
 * left out. Accepting one still sends the id itself. */
export const licenceName = (id: string | undefined): string =>
  (id || "").replace(/^LicenseRef-/, "");

/** What a licence with terms (opt-in, or restricted to non-commercial use) asks before a
 * download, said beside the Download button so it is never hidden: the words before the
 * licence's name and after it. Null for a licence that asks nothing, or a model on disk. */
export function licenceNeed(e: ModelEntry): [string, string] | null {
  if (e.installed || (e.tier !== "opt-in" && e.tier !== "restricted")) return null;
  if (e.accepted)
    return [
      "You accepted its licence",
      e.tier === "restricted" ? ", for non-commercial use only" : "",
    ];
  return [
    "Needs you to accept its licence",
    e.tier === "restricted" ? ", for non-commercial use only" : "",
  ];
}

/** The download size of a list of models in GB; models whose size isn't known count as nothing
 * (the detector and the filter are a few megabytes). */
export const totalGb = (needs: Need[]) => needs.reduce((sum, n) => sum + (n.entry.size_gb || 0), 0);

/** A download the page started, as /api/manage/models gives it (src/wavescribe/downloads.py). */
export interface DownloadJob {
  model: string;
  state: string; // running, stopping, done, failed, stopped
  error?: string | null;
  note?: string | null;
  bytes?: number | null;
  total_bytes?: number | null;
  percent?: number | null;
  speed?: number | null; // bytes a second, once measured
  eta_s?: number | null;
}

/** The downloads of the models the stations wait for (`ids`), as the reading view's notice says
 * them: those running added up into one (for progressText), and the first that failed. */
export function awaitedDownload(
  downloads: Record<string, DownloadJob> | undefined,
  ids: string[],
): { running: DownloadJob | null; failed: DownloadJob | null } {
  const jobs = ids.map((id) => downloads?.[id]).filter((j): j is DownloadJob => !!j);
  const running = jobs.filter((j) => j.state === "running" || j.state === "stopping");
  const failed = jobs.find((j) => j.state === "failed") || null;
  if (!running.length) return { running: null, failed };
  const sum = (f: (j: DownloadJob) => number | null | undefined) =>
    running.reduce((s, j) => s + (f(j) || 0), 0);
  const bytes = sum((j) => j.bytes);
  const total = running.every((j) => j.total_bytes) ? sum((j) => j.total_bytes) : null;
  const speed = running.every((j) => j.speed != null) ? sum((j) => j.speed) : null;
  const eta_s = total != null && speed ? Math.round(Math.max(0, total - bytes) / speed) : null;
  return {
    running: {
      model: running.map((j) => j.model).join(", "),
      state: "running",
      bytes,
      total_bytes: total,
      speed,
      eta_s,
    },
    failed,
  };
}

/** A download's speed: 12 MB/s, 2.4 MB/s, 800 kB/s. */
export function speedText(bps: number): string {
  if (bps >= 10e6) return `${Math.round(bps / 1e6)} MB/s`;
  if (bps >= 1e6) return `${(bps / 1e6).toFixed(1)} MB/s`;
  return `${Math.max(1, Math.round(bps / 1e3))} kB/s`;
}

/** The time a download has left at its measured speed, rounded as a person would say it. */
export function timeLeft(s: number): string {
  if (s < 60) return `about ${Math.max(5, Math.round(s / 5) * 5)} s left`;
  const min = Math.round(s / 60);
  if (min < 60) return `about ${min} min left`;
  const h = Math.floor(min / 60),
    rest = min % 60;
  return `about ${h} h${rest ? ` ${rest} min` : ""} left`;
}

/** Part of a whole: "2.1 of 5.5 GB", "340 MB of 1.6 GB", "0 MB of 600 MB". */
export function ofText(part: number, whole: number): string {
  if (part >= 0.95e9 && whole >= 0.95e9) return `${(part / 1e9).toFixed(1)} of ${sizeText(whole)}`;
  return `${part < 0.5e6 ? "0 MB" : sizeText(part)} of ${sizeText(whole)}`;
}

/** How much of a model that isn't installed an earlier download kept, which Continue goes on
 * from: "2.1 of 5.5 GB downloaded"; null when nothing worth saying is kept. */
export function keptText(e: ModelEntry): string | null {
  const have = e.have_bytes || 0;
  if (e.installed || have < 0.5e6) return null;
  return e.left_bytes != null
    ? `${ofText(have, have + e.left_bytes)} downloaded`
    : `${sizeText(have)} downloaded`;
}

/** A model that isn't whole on this Mac, as the server says it, with the way out: null when it is
 * whole, or not downloaded at all. */
export function damagedText(e: ModelEntry): string | null {
  return !e.installed && e.damaged
    ? `${modelName(e)} isn't whole on this Mac (${e.damaged}): download it again.`
    : null;
}

/** What a download that was cut off left of a model that no download continues, said plainly;
 * null when there is nothing worth saying. */
export function cutText(e: ModelEntry): string | null {
  const cut = e.cut_bytes || 0;
  if (e.installed || cut < 0.5e6) return null;
  return `${sizeText(cut)} of a file that was cut off can't be continued: that file downloads again from its beginning.`;
}

/** A running download in two parts: how much has arrived, and its speed with the time left
 * (only once the speed is measured: nothing is guessed). */
export function progressText(j: DownloadJob): [string, string] {
  const done = j.bytes || 0;
  const amount = j.total_bytes
    ? ofText(done, j.total_bytes)
    : `${done < 0.5e6 ? "0 MB" : sizeText(done)} so far`;
  if (j.speed == null) return [amount, "measuring the speed…"];
  if (j.speed === 0) return [amount, "nothing arriving"];
  return [amount, speedText(j.speed) + (j.eta_s != null ? ` · ${timeLeft(j.eta_s)}` : "")];
}

/** Whether what is left to download fits the free space on its disk, and the sentence that
 * says so: the free space when it fits, the shortfall when it doesn't. Sizes unknown: fits. */
export function roomText(
  left: number | null | undefined,
  free: number | null | undefined,
): [boolean, string | null] {
  if (free == null) return [true, null];
  if (left != null && left > free)
    return [
      false,
      `Not enough room: ${sizeText(left)} to download and ${sizeText(free)} free on this disk. Make room first.`,
    ];
  return [true, `${sizeText(free)} free on this disk`];
}

/** The same for several models at once (Download what's missing), added up per disk; the first
 * disk without room, else the free space when they share one disk. */
export function roomForAll(
  entries: { left_bytes?: number | null; free_bytes?: number | null; disk?: string | null }[],
): [boolean, string | null] {
  const disks = new Map<string, { left: number; free: number }>();
  for (const e of entries) {
    if (e.disk == null || e.free_bytes == null) continue;
    const d = disks.get(e.disk) || { left: 0, free: e.free_bytes };
    d.left += e.left_bytes || 0;
    disks.set(e.disk, d);
  }
  for (const d of disks.values()) if (d.left > d.free) return roomText(d.left, d.free);
  return disks.size === 1 ? roomText(0, [...disks.values()][0].free) : [true, null];
}

/** A sentence the server sends in lower case without its full stop, as the page shows it. */
export const sentence = (s: string) =>
  s[0].toUpperCase() + s.slice(1) + (/[.?]$/.test(s) ? "" : ".");

/** Bytes as the command line says them (modelfetch.size_text): 7.9 GB, 340 MB, under 1 MB.
 * Decimal, as models.toml's sizes and the Finder are. */
export function sizeText(n: number): string {
  if (n >= 0.95e9) return `${(n / 1e9).toFixed(1)} GB`;
  return n >= 0.5e6 ? `${Math.max(1, Math.round(n / 1e6))} MB` : "under 1 MB";
}

/** What becomes of what uses a model once it is removed, by its job; null for a job with no
 * such sentence. Said only when something plans to use it. */
export function afterRemoval(capability: string): string | null {
  switch (capability) {
    case "asr":
      return "Stations that use it switch to the next installed model in the order, or play without text until one is downloaded.";
    case "vad":
      return "Unless another speech detector is installed, stations play without text until one is downloaded.";
    case "translate":
      return "Unless another translator is installed, nothing is translated until one is downloaded.";
    case "gate":
      return "Unless another music filter is installed, songs are written down too.";
    default:
      return null;
  }
}

/** A download's state in a word, and the sentence that goes under it: why it failed, or what
 * the next download does with what a stopped one kept. */
export function downloadState(j: DownloadJob): [string, string | null] {
  switch (j.state) {
    case "running":
      return ["downloading", null];
    case "stopping":
      return ["stopping…", null];
    case "stopped":
      return ["stopped", j.note ? sentence(j.note) : null];
    case "failed":
      return ["failed", j.error ? sentence(j.error) : null];
    default:
      return [j.state, null];
  }
}

/** The model that writes summaries and answers questions (the models view's `llm`), as Summary
 * and Ask offer it in place on this machine: `none` fits; one to `get` (its licence to accept
 * first, where its tier asks; `kept`: an earlier download goes on); `downloading`; `failed`,
 * with Retry; or `here`, on disk but not started by this run (no download). Null from a server
 * that doesn't say (no `llm` in its view): the page says what it said before. */
export type LlmOffer =
  | { kind: "none" }
  | { kind: "get"; entry: ModelEntry; accept: boolean; kept: boolean }
  | { kind: "downloading"; entry: ModelEntry; job: DownloadJob }
  | { kind: "failed"; entry: ModelEntry; job: DownloadJob }
  | { kind: "here"; entry: ModelEntry };

export function llmOffer(
  m:
    | { models: ModelEntry[]; llm?: string | null; downloads?: Record<string, DownloadJob> }
    | null
    | undefined,
): LlmOffer | null {
  if (!m || m.llm === undefined) return null;
  const entry = m.llm ? m.models.find((e) => e.id === m.llm) : undefined;
  if (!entry) return { kind: "none" };
  if (entry.installed) return { kind: "here", entry };
  const job = m.downloads?.[entry.id];
  if (job && (job.state === "running" || job.state === "stopping"))
    return { kind: "downloading", entry, job };
  if (job?.state === "failed") return { kind: "failed", entry, job };
  return { kind: "get", entry, accept: needsLicence(entry), kept: !!keptText(entry) };
}

/** What the writing model is offered for: Summary's, or Ask's. */
export type LlmFor = "summaries" | "questions";

/** What Summary and Ask say under their "off" sentence on this machine, and the one thing to do
 * there: download (`label`: the button's words), accept the licence first, retry, or look under
 * Languages. A running download's numbers go under its bar, not in `line`. */
export function llmWords(
  o: LlmOffer,
  what: LlmFor,
): {
  line: string;
  act: "download" | "accept" | "retry" | "settings" | null;
  label: string | null;
} {
  const does = what === "summaries" ? "writes summaries" : "answers questions";
  if (o.kind === "none")
    return { line: `No model that ${does} fits this machine.`, act: "settings", label: null };
  const name = modelName(o.entry);
  if (o.kind === "downloading") {
    return {
      line: `Downloading ${name}. ${what === "summaries" ? "Summaries can be made" : "You can ask"} once it's here.`,
      act: null,
      label: null,
    };
  }
  if (o.kind === "failed")
    return {
      line: `The download of ${name} failed: ${o.job.error ? o.job.error.replace(/[.]$/, "") : "it didn't say why"}.`,
      act: "retry",
      label: "Retry",
    };
  if (o.kind === "here") {
    return {
      line: o.entry.error
        ? `${name} is downloaded but failed to load: ${o.entry.error.replace(/[.]$/, "")}.`
        : `${name} is downloaded, but this run isn't using it.`,
      act: "settings",
      label: null,
    };
  }
  const line = `${name} ${does} on this machine, offline. It is downloaded once.`;
  if (o.accept)
    return {
      line: `${line} Its licence (${licenceName(o.entry.license)}) asks you to accept it first.`,
      act: "accept",
      label: "Accept the licence…",
    };
  if (o.kept)
    return {
      line: `${name} ${does} on this machine, offline. ${keptText(o.entry)} already: Continue goes on from there.`,
      act: "download",
      label: `Continue${o.entry.left_bytes ? ` · ${sizeText(o.entry.left_bytes)}` : ""}`,
    };
  const size = modelSize(o.entry);
  return { line, act: "download", label: `Download${size ? ` · ${size}` : ""}` };
}

/** The header's ask row while Ask is off for want of the model, on this machine: one short line;
 * choosing it opens Ask, where the offer is (nothing to open while none fits). */
export function llmAskRow(o: LlmOffer): string {
  if (o.kind === "none") return "No model that answers questions fits this machine";
  const name = modelName(o.entry);
  if (o.kind === "downloading") return `Asking waits for ${name}: ${progressText(o.job)[0]}`;
  if (o.kind === "failed") return `Asking needs ${name}: its download failed, open Ask to retry`;
  if (o.kind === "here") return `Asking needs ${name}, downloaded but not in use: open Ask`;
  // Short enough for a phone's row; its size is on Ask.
  return `Asking needs ${name}: open Ask to ${o.accept ? "accept its licence" : o.kept ? "continue its download" : "download it"}`;
}
