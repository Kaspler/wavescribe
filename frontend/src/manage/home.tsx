// The home's language on the page (lib/homeLanguage.ts): loaded once from
// /api/v1/home-language and kept for every form; a server without the route answers 404 and
// the page does what it did before. The control that chooses it (languages, or None), and its
// place in Settings → Languages.
import { useEffect, useState } from "react";
import {
  type Home,
  type HomeChoice,
  type ReachStation,
  changes,
  choiceOf,
  followLine,
  followSentence,
  homeBody,
  homeFrom,
  translateReachOf,
  USE_YOURS,
} from "../lib/homeLanguage";
import { langNameEn, sameLang } from "../lib/lang";
import { offerLanguages, ownLanguages } from "../lib/offer";
import { emit, useTopics } from "../lib/store";
import { ActButton, Button, Check, LangChips, Section } from "../components/ui";
import { askCard } from "../shell/cardAsk";
import { v1 } from "../lib/http";
import { usePoll } from "../lib/poll";
import { andWords } from "../lib/words";

export const H = { home: null as Home | null, loaded: false };
let loading: Promise<void> | null = null;

/** Asks the server once (`again`: once more, for a page showing the setting itself). */
export function loadHome(again = false): Promise<void> {
  if (loading && !again) return loading;
  loading = v1("GET", "/api/v1/home-language")
    .then((v) => {
      H.home = homeFrom(v);
    })
    .catch(() => {
      H.home = null;
    })
    .finally(() => {
      H.loaded = true;
      emit("home");
    });
  return loading;
}

/** The home's language (null: the server has no such route) and whether it has been asked yet. */
export function useHome(again = false): { home: Home | null; loaded: boolean } {
  useTopics("home");
  useEffect(() => {
    void loadHome(again);
  }, [again]);
  return { home: H.home, loaded: H.loaded };
}

/** Saves the choice (None included) and keeps what the server answers. */
export async function saveHome(c: HomeChoice): Promise<void> {
  H.home = homeFrom(await v1("POST", "/api/v1/home-language", { body: homeBody(c) })) ?? H.home;
  emit("home");
}

/** Said under the question in a new station's form, while it was never answered. */
export const HOME_LINE =
  "Also used for new stations, summaries and the reasons rules give; change it under Settings → Languages.";

/** Your languages, in words: "French and German", or none (the original words). */
export const yoursWords = (h: Home) =>
  h.state === "set" ? andWords(h.translate_to.map(langNameEn)) : "none, so the original words";

/** Said by a station's "Translate into": whether it follows your languages (Settings →
 * Languages) or has its own, with the way from one to the other: "Use your
 * languages" puts its own back; changing the languages, or "Choose its own", makes them its own. */
export function FollowWord({
  home,
  follows,
  onUse,
  onOwn,
}: {
  home: Home;
  follows: boolean;
  onUse?: () => void;
  onOwn?: () => void;
}) {
  // The sentence, then its one action on a line of its own, as the page's quiet text action.
  const act = follows
    ? onOwn
      ? (["Choose its own", onOwn] as const)
      : null
    : onUse
      ? ([USE_YOURS, onUse] as const)
      : null;
  return (
    <span className="m-follow">
      <span className="m-follow-say">{followSentence(home, follows, yoursWords(home))}</span>
      {act && (
        <button type="button" className="m-follow-act" onClick={act[1]}>
          {act[0]}
        </button>
      )}
    </span>
  );
}

/** The languages to translate into, or None. `spoken`: a station's own language, not offered
 * as one to translate it into. */
export function HomeChoiceEdit({
  value,
  onChange,
  spoken,
}: {
  value: HomeChoice;
  onChange: (c: HomeChoice) => void;
  spoken?: string;
}) {
  const own = ownLanguages()
    .filter((t) => !sameLang(t, spoken))
    .slice(0, 2);
  return (
    <div className="m-home">
      {!value.none && (
        <LangChips
          value={value.langs}
          onChange={(langs) => onChange({ langs, none: false })}
          known={offerLanguages().filter((t) => !sameLang(t, spoken))}
          offer={own}
          label="Add a language to translate into"
        />
      )}
      <Check
        checked={value.none}
        onChange={(none) => onChange({ langs: none ? [] : value.langs, none })}
      >
        None: keep the original words
      </Check>
    </div>
  );
}

/** What the home's language is now, and what that means for what isn't chosen elsewhere. */
function stateLine(h: Home): string {
  if (h.state === "set") {
    const main = langNameEn(h.translate_to[0]);
    return `Summaries and the reasons rules give are written in ${main}${h.translate_to.length > 1 ? ", the first of your languages" : ""}.`;
  }
  if (h.state === "none")
    return "The original words are kept. Summaries ask which language to write in, and the reasons rules give are in the language that was heard.";
  return "Not chosen yet. Until it is, summaries ask which language to write in, and the reasons rules give are in the language that was heard.";
}

/** Under Translate into, what it reaches: how many stations each language is translated into,
 * and the stations with languages of their own, each opening its card at Edit, where Use your
 * languages makes it follow yours again. This is the one place for the languages of every
 * station: one station's own stay on its card. */
function Reach({ home }: { home: Home }) {
  const { data } = usePoll(
    () => v1("GET", "/api/v1/stations") as Promise<{ stations?: ReachStation[] }>,
    null,
    {
      key: home,
    },
  );
  const { rows, total, own } = translateReachOf(data?.stations, home);
  if (!total) return null;
  const names = own.map((s, i) => (
    <span key={s.id}>
      {i === 0 ? "" : i === own.length - 1 ? " and " : ", "}
      <a
        href={`#/s/${s.id}`}
        title="Opens its card in Read, at Edit"
        onClick={() => askCard(s.id, true)}
      >
        {s.name}
      </a>
    </span>
  ));
  return (
    <>
      {rows.length > 0 && (
        <ul className="m-langs m-reach" aria-label="Stations translated into each language">
          {rows.map((r) => (
            <li key={r.lang}>
              <span className="m-lang-name">{langNameEn(r.lang)}</span>
              <span className="m-muted num">
                {r.n} of {total} {total === 1 ? "station" : "stations"}
              </span>
            </li>
          ))}
        </ul>
      )}
      {own.length > 0 && (
        <p className="m-hint m-reach-own">
          {own.length === 1 ? (
            <>
              {names} has languages of its own: changing yours leaves it as it is. On its card,{" "}
              {USE_YOURS} makes it follow yours.
            </>
          ) : (
            <>
              With languages of their own: {names}. Changing yours leaves them as they are; on a
              card, {USE_YOURS} makes it follow yours.
            </>
          )}
        </p>
      )}
    </>
  );
}

/** Settings → Languages: the home's language, shown in each of its three states and
 * changed here, with what it reaches. Nothing shows when the server has no such route. */
export function HomeLanguage() {
  const { home, loaded } = useHome(true);
  const [edit, setEdit] = useState<HomeChoice | null>(null);
  if (!loaded || !home) return null;
  const c = edit ?? choiceOf(home);
  return (
    <Section
      id="home-lang"
      title="Translate into"
      description="Your languages: every station is translated into them, unless you gave one its own."
    >
      <p className="m-line" aria-live="polite">
        {stateLine(home)}
      </p>
      <HomeChoiceEdit value={c} onChange={setEdit} />
      {/* Where it comes from, only when it really is the stations file, after the choice it is about. */}
      {home.source === "file" && home.state !== "unset" && (
        <p className="m-hint">Set in the stations file; choosing here replaces it.</p>
      )}
      {edit && changes(home, edit) && (
        <>
          {followLine(home.following) && (
            <p id="home-follow" className="m-hint m-follow">
              {followLine(home.following)}
            </p>
          )}
          <div className="m-actions">
            <ActButton
              variant="primary"
              done="Saved"
              aria-describedby={followLine(home.following) ? "home-follow" : undefined}
              run={async () => {
                await saveHome(edit);
                setEdit(null);
              }}
            >
              Save
            </ActButton>
            <Button variant="ghost" onClick={() => setEdit(null)}>
              Cancel
            </Button>
          </div>
        </>
      )}
      <Reach home={home} />
      <p className="m-hint">
        Each further language is one more translation of every line: the Mac works harder, and lines
        take a little longer to appear. Readers choose their own language in Read, under Aa (text
        size and languages). Alerts always use the source-language text.
      </p>
    </Section>
  );
}
