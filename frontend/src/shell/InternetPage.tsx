// The Internet place: stations from around the world. Search the directory, hear one through
// Wavescribe before anything is kept (a trial: POST /api/v1/hear, sound only, nothing written
// down), keep it with the one Keep; the chosen station on a card beside the list; Paste a link, an
// address or a playlist told apart by itself; another Wavescribe under Other ways.
import { useEffect, useId, useRef, useState } from "react";
import { A, playSource, stopAudio } from "../lib/audio";
import { copyText } from "../lib/copy";
import { langNameEn } from "../lib/lang";
import { Menu, MenuItem, isMenuKey, useMenu } from "../lib/menu";
import { keepsSystemMenu } from "../lib/ownMenu";
import { S } from "../lib/live";
import { emit, useTopics } from "../lib/store";
import { useDocumentTitle } from "../lib/title";
import { day } from "../lib/time";
import { trialById } from "../lib/trials";
import { V } from "../lib/view";
import { Icon } from "../components/Icon";
import { ActButton, Button, Check, Input, LangPicker, Tag, act, cx } from "../components/ui";
import { type Any, v1 } from "../lib/http";
import { usePoll } from "../lib/poll";
import { knownLangs } from "../manage/api";
import { RemoteMode } from "../manage/Internet";
import { CardFacts, CardFrame } from "./StationCard";
import { openKeep } from "./keep";
import {
  type DirStation,
  formatWords,
  hearState,
  keptAt,
  linkKind,
  rowMeta,
  trialName,
} from "./internet";
import { ADDRESS_LONG, addressLong, directorySearchLong, playlistLong } from "../lib/limits";
import { siteOf } from "./keepWords";
import { FirstVisit } from "../help/FirstVisit";
import "../manage/manage.css";
import "./shell.css";

// -- Hear it -----------------------------------------------------------------------------------

/** The trial each address is heard through, the address being asked for, and why one couldn't. */
const H = {
  byUrl: {} as Record<string, string>,
  asking: null as string | null,
  error: {} as Record<string, string>,
};

/** Hears `url` through Wavescribe: the server starts a trial (nothing kept), the page's one player
 * plays it, and the bar says where it comes from. */
async function hear(url: string, name: string) {
  delete H.error[url];
  const long = addressLong(url);
  if (long) {
    H.error[url] = long;
    emit("hear");
    return;
  }
  H.asking = url;
  emit("hear");
  try {
    const named = trialName(name || "");
    const r = await v1("POST", "/api/v1/hear", { body: { url, name: named || undefined } });
    H.byUrl[url] = r.trial.id;
    H.asking = null;
    emit("hear");
    await playSource(r.trial.id, r.trial.name || name);
  } catch (e) {
    H.asking = null;
    H.error[url] = (e as Error).message;
    emit("hear");
  }
}

/** Stops it at once: the player, and the trial on the server (it would stop by itself soon). */
function stopHearing(url: string) {
  stopAudio();
  const id = H.byUrl[url];
  if (id) void v1("DELETE", "/api/v1/hear/{id}", { params: { id } }).catch(() => {});
}

function useHear(url: string) {
  useTopics("hear", "audio", "status");
  const id = H.byUrl[url];
  const h = hearState(trialById(S.trials, id), !!id && A.playing === id, H.asking === url);
  return { ...h, why: H.error[url] || h.why };
}

function HearButton({ url, name, primary }: { url: string; name: string; primary?: boolean }) {
  const h = useHear(url);
  return (
    <Button
      size={primary ? "md" : "sm"}
      variant={h.act === "stop" ? "secondary" : primary ? "primary" : "ghost"}
      icon={h.act === "stop" ? "stop" : "play"}
      busy={h.act === "trying"}
      onClick={() => (h.act === "stop" ? stopHearing(url) : void hear(url, name))}
    >
      {h.act === "stop" ? "Stop" : h.act === "trying" ? "Trying…" : "Hear it"}
    </Button>
  );
}

/** The one Add as a station, for a station from the directory or a pasted link. */
const keepIt = (st: DirStation, onKept: () => void) =>
  openKeep(
    { address: st.url, name: st.name, language: st.languages?.[0], hls: st.hls, checked: true },
    { onKept },
  );

/** Add as a station, or that it is one of your stations already. */
function KeepButton({
  st,
  kept,
  onKept,
  size = "sm",
}: {
  st: DirStation;
  kept: Any | null;
  onKept: () => void;
  size?: "sm" | "md";
}) {
  if (kept)
    return (
      <Tag tone={kept.disabled ? "muted" : "good"}>Your station{kept.disabled ? ", off" : ""}</Tag>
    );
  return (
    <Button
      size={size}
      icon="plus"
      aria-label={st.name ? `Add ${st.name} as a station…` : undefined}
      onClick={() => keepIt(st, onKept)}
    >
      Add as a station…
    </Button>
  );
}

// -- the page ----------------------------------------------------------------------------------

/** `sub`: "link" for Paste a link; `onSub` goes there and back. */
export function InternetPage({
  sub = "",
  onSub,
}: {
  sub?: "" | "link";
  onSub: (s: "" | "link") => void;
}) {
  useTopics("narrow");
  const { data: view, reload } = usePoll(() => v1("GET", "/api/v1/stations"), null);
  const kept: Any[] = ((view?.stations || []) as Any[]).filter(
    (s: Any) => s.stream || s.stream_hls,
  );
  const [sel, setSel] = useState<DirStation | null>(null);
  const onKept = () => {
    void reload();
  };
  useDocumentTitle(...(sub === "link" ? ["Paste a link", "Internet"] : ["Internet"]));
  // On a phone the chosen row opens under itself, without its name and buttons again.
  const card = sel && (
    <NetCard st={sel} kept={keptAt(sel.url, kept)} onKept={onKept} inline={V.narrow} />
  );
  return (
    <div className={cx("inet", !V.narrow && "has-side")}>
      <div className="inet-main">
        {sub === "link" ? (
          <PasteLink kept={kept} onKept={onKept} onBack={() => onSub("")} />
        ) : (
          <Directory
            kept={kept}
            sel={sel}
            onSel={setSel}
            card={V.narrow ? card : null}
            onKept={onKept}
            onLink={() => onSub("link")}
          />
        )}
      </div>
      {!V.narrow && sub !== "link" && (
        <aside className="inet-side" aria-label="The chosen station">
          {card || (
            <p className="inet-empty">
              Choose a station to see it here: where it comes from, its sound, and what adding it
              does.
            </p>
          )}
        </aside>
      )}
    </div>
  );
}

function Directory({
  kept,
  sel,
  onSel,
  card,
  onKept,
  onLink,
}: {
  kept: Any[];
  sel: DirStation | null;
  onSel: (st: DirStation) => void;
  card: React.ReactNode;
  onKept: () => void;
  onLink: () => void;
}) {
  const [q, setQ] = useState("");
  const [lang, setLang] = useState("");
  const [country, setCountry] = useState("");
  const [online, setOnline] = useState(false);
  const [info, setInfo] = useState("");
  const [rows, setRows] = useState<DirStation[] | null>(null);
  const search = async () => {
    // a paste longer than the directory search takes is said so, not cut short or sent
    const long = directorySearchLong(q);
    if (long) throw new Error(long);
    const r: Any = await v1("GET", "/api/v1/catalog/stations", {
      query: {
        q,
        language: lang || undefined,
        country: country.toUpperCase() || undefined,
        online,
      },
    });
    setInfo(
      r.source === "none"
        ? "No offline copy of the directory yet: download it (about 10 MB), or search online."
        : r.source === "snapshot"
          ? `Offline copy from ${day(r.snapshot_at)}.`
          : "Searched online.",
    );
    setRows(r.source === "none" ? null : r.results);
  };
  // The first look stays on this machine. Without an offline copy there is nothing to search
  // locally, so Search goes online until the copy is downloaded or the box is cleared.
  useEffect(() => {
    act(async () => {
      const r: Any = await v1("GET", "/api/v1/catalog/stations", { query: { online: false } });
      if (r.source === "none") {
        setOnline(true);
        setInfo(
          "No offline copy of the directory yet, so Search asks Radio Browser online. Download the directory (about 10 MB) to search without a connection.",
        );
      } else {
        setInfo(`Offline copy from ${day(r.snapshot_at)}.`);
        setRows(r.results);
      }
    });
  }, []);
  const refresh = async () => {
    let r: Any = await v1("POST", "/api/v1/catalog/stations/refresh");
    setInfo("Downloading the Radio Browser directory…");
    while (r.refresh?.state === "running" || r.state === "running") {
      await new Promise((ok) => setTimeout(ok, 2000));
      r = await v1("GET", "/api/v1/catalog/stations");
    }
    const st = r.refresh || r;
    setInfo(
      st.state === "failed"
        ? `Download failed: ${st.error}`
        : `Directory saved: ${st.count ?? "?"} stations.`,
    );
  };
  return (
    <>
      <h1 className="inet-h1">Stations from around the world</h1>
      <FirstVisit screen="internet" />
      <p className="inet-lead">
        Hear any of them now. Add the ones you want written down and translated: they appear in
        Read.
      </p>
      <div className="inet-find" role="search">
        <Input
          type="search"
          value={q}
          placeholder="Name, city or tag"
          aria-label="Search the directory"
          className="inet-q"
          onChange={(e) => setQ(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter") act(search);
          }}
        />
        <LangPicker
          value={lang}
          onChange={setLang}
          options={knownLangs()}
          label="Language"
          placeholder="Any language"
          className="inet-lang"
        />
        <Input
          value={country}
          placeholder="Country"
          aria-label="Country code, two letters"
          size={8}
          maxLength={2}
          className="inet-country"
          onChange={(e) => setCountry(e.target.value)}
        />
        <ActButton variant="primary" icon="search" run={search}>
          Search
        </ActButton>
        <Button icon="link" onClick={onLink}>
          Paste a link
        </Button>
      </div>
      <div className="inet-src">
        <Check checked={online} onChange={setOnline}>
          Search online
        </Check>
        <ActButton size="sm" variant="ghost" icon="download" run={refresh}>
          Download the directory
        </ActButton>
        {info && <span>{info}</span>}
      </div>
      {kept.length > 0 && (
        <p className="inet-kept">
          <span>Your internet stations:</span>
          {kept.map((s) => (
            <Tag key={s.id} tone={s.disabled ? "muted" : "good"}>
              {s.name}
              {s.disabled ? ", off" : ""}
            </Tag>
          ))}
        </p>
      )}
      {rows &&
        (rows.length ? (
          <ul className="inet-rows" aria-label="Stations found">
            {rows.map((st, i) => (
              <Row
                key={`${st.url}-${i}`}
                st={st}
                kept={keptAt(st.url, kept)}
                selected={sel?.url === st.url}
                onSel={() => onSel(st)}
                onKept={onKept}
              >
                {sel?.url === st.url && card}
              </Row>
            ))}
          </ul>
        ) : (
          <p className="inet-none">No station matches.</p>
        ))}
      <p className="inet-foot">
        From Radio Browser, a free directory of about 54,000 stations; searches use the offline copy
        unless you search online. What you hear comes from the internet through Wavescribe, and
        nothing is kept until you add it as a station.
      </p>
    </>
  );
}

/** A station in a list: its name and line (which choose it for the card, where there is one),
 * Hear it and Keep. A secondary click on the row, or Shift+F10 / the context-menu key on its
 * name, opens the same actions as a menu, with its name and address to copy. */
function Row({
  st,
  kept,
  selected = false,
  onSel,
  onKept,
  children,
}: {
  st: DirStation;
  kept: Any | null;
  selected?: boolean;
  onSel?: () => void;
  onKept: () => void;
  children?: React.ReactNode;
}) {
  const h = useHear(st.url);
  const menu = useMenu(`inet-${useId()}`);
  const onMenu = (e: React.MouseEvent<HTMLElement>) => {
    // the card under the row and selected text keep their own
    if (keepsSystemMenu(e.target) || (e.target as Element).closest(".inet-inline, .menu-pop"))
      return;
    e.preventDefault();
    menu.show("row", e.currentTarget, { x: e.clientX, y: e.clientY });
  };
  const menuKey = (e: React.KeyboardEvent<HTMLElement>) => {
    if (!isMenuKey(e)) return;
    e.preventDefault();
    menu.show("row", e.currentTarget);
  };
  const then =
    (f: () => void, back = true) =>
    () => {
      menu.close(back);
      f();
    };
  const said = (
    <>
      <span className="inet-name" dir="auto">
        {st.name}
        {h.act === "stop" && <Bars />}
      </span>
      <span className={cx("inet-meta", !onSel && !rowMeta(st, langNameEn) && "mono")}>
        {rowMeta(st, langNameEn) || (onSel ? "" : st.url)}
        {st.ok === false && " · the directory couldn't reach it lately"}
      </span>
    </>
  );
  return (
    <li className={cx("inet-row", selected && "is-sel")} onContextMenu={onMenu}>
      {onSel ? (
        <button
          type="button"
          className="inet-pick"
          aria-pressed={selected}
          onClick={onSel}
          onKeyDown={menuKey}
        >
          {said}
        </button>
      ) : (
        <div className="inet-pick">{said}</div>
      )}
      <Menu menu={menu} label={st.name}>
        {h.act !== "trying" && (
          <MenuItem
            onSelect={then(() =>
              h.act === "stop" ? stopHearing(st.url) : void hear(st.url, st.name),
            )}
          >
            {h.act === "stop" ? "Stop" : "Hear it"}
          </MenuItem>
        )}
        {!kept && (
          <MenuItem onSelect={then(() => keepIt(st, onKept), false)}>Add as a station…</MenuItem>
        )}
        {onSel && !selected && <MenuItem onSelect={then(onSel, false)}>Details</MenuItem>}
        <MenuItem onSelect={then(() => copyText(st.name))}>Copy its name</MenuItem>
        <MenuItem onSelect={then(() => copyText(st.url))}>Copy its address</MenuItem>
      </Menu>
      <div className="inet-acts">
        <HearButton url={st.url} name={st.name} />
        <KeepButton st={st} kept={kept} onKept={onKept} />
      </div>
      {h.why && (
        <p className="inet-why" role="status">
          {h.why}
        </p>
      )}
      {children && <div className="inet-inline">{children}</div>}
    </li>
  );
}

/** Three bars beside what plays. */
const Bars = () => (
  <span className="inet-bars" aria-label="playing">
    <i />
    <i />
    <i />
  </span>
);

/** The chosen station's card: sound only. Nothing it says is live text: what is heard here isn't
 * written down until it is kept. */
function NetCard({
  st,
  kept,
  onKept,
  inline,
}: {
  st: DirStation;
  kept: Any | null;
  onKept: () => void;
  inline?: boolean;
}) {
  const h = useHear(st.url);
  const langs = (st.languages || []).map(langNameEn).join(", ");
  const rows = (
    [
      ["Address", st.url],
      ["Sound", formatWords(st.codec, st.bitrate_kbps, st.hls) || "known once it plays"],
      ["Country", st.country || st.countrycode || ""],
      ["Tags", (st.tags || []).slice(0, 6).join(", ")],
      ["Listed by", "Radio Browser, a free directory"],
      ["Last check", st.ok === false ? "the directory couldn't reach it" : ""],
    ] as [string, string][]
  ).filter(([, v]) => v);
  const lines = (
    <>
      <p className="card-line">
        <Icon name="languages" size={14} />
        {langs
          ? `Speaks ${langs}, as the directory says`
          : "The directory doesn't say what it speaks"}
      </p>
      {!kept && (
        <p className="card-line">
          <Icon name="info" size={14} />
          Nothing is kept while you hear it. Add as a station asks its name and language, then
          writes it down from then on.
        </p>
      )}
      <CardFacts rows={rows} id="inet.details" />
    </>
  );
  if (inline) return <div className="card-body inet-card-inline">{lines}</div>;
  return (
    <CardFrame title={st.name} sub={`On the internet · ${st.country || siteOf(st.url)}`}>
      <div className="card-acts">
        <HearButton url={st.url} name={st.name} primary />
        {kept ? (
          <span className="card-kept">
            <Icon name="check" size={14} />
            {kept.disabled ? "Your station, switched off" : "Your station · written down, in Read"}
          </span>
        ) : (
          <KeepButton st={st} kept={null} onKept={onKept} size="md" />
        )}
      </div>
      {h.why && <p className="card-why">{h.why}</p>}
      {lines}
    </CardFrame>
  );
}

// -- Paste a link ------------------------------------------------------------------------------

type Checked =
  | { kind: "plays"; url: string; probe: Any }
  | { kind: "list"; entries: { name: string; url: string; hls?: boolean }[] }
  | { kind: "trouble"; text: string; why?: string; url?: string };

function PasteLink({
  kept,
  onKept,
  onBack,
}: {
  kept: Any[];
  onKept: () => void;
  onBack: () => void;
}) {
  const [text, setText] = useState("");
  // A playlist's own text, pasted whole: the field shows its first line.
  const [pasted, setPasted] = useState<string | null>(null);
  const [res, setRes] = useState<Checked | null>(null);
  const [checking, setChecking] = useState(false);
  const [other, setOther] = useState(false);
  const field = useRef<HTMLInputElement>(null);
  useEffect(() => {
    field.current?.focus();
  }, []);
  const check = async (value: string) => {
    const k = linkKind(value);
    setRes(null);
    if (k === "bad") {
      setRes({
        kind: "trouble",
        text: "Paste a link that starts with http:// or https://, or a playlist as it is.",
      });
      return;
    }
    if (k === "long") {
      setRes({ kind: "trouble", text: ADDRESS_LONG });
      return;
    }
    const tooLong = k === "text" ? playlistLong(value) : null;
    if (tooLong) {
      setRes({ kind: "trouble", text: tooLong });
      return;
    }
    setChecking(true);
    try {
      if (k !== "address") {
        try {
          const r: Any = await (k === "text"
            ? v1("POST", "/api/v1/playlist", { body: { text: value } })
            : v1("POST", "/api/v1/playlist", { body: { url: value.trim() } }));
          setRes(
            r.entries?.length
              ? { kind: "list", entries: r.entries }
              : { kind: "trouble", text: "The playlist lists no stations." },
          );
        } catch (e) {
          setRes({ kind: "trouble", text: `Couldn't read the playlist: ${(e as Error).message}` });
        }
        return;
      }
      const url = value.trim();
      let r: Any;
      try {
        r = await v1("POST", "/api/v1/probe", { body: { url, detect: false } });
      } catch (e) {
        setRes({ kind: "trouble", text: `Couldn't check it: ${(e as Error).message}`, url });
        return;
      }
      if (r.probe.ok) {
        setRes({ kind: "plays", url, probe: r.probe });
        return;
      }
      // An address that doesn't play may be a playlist that doesn't end like one.
      const list = await v1("POST", "/api/v1/playlist", { body: { url } }).catch(() => null);
      if (list?.entries?.length) {
        setRes({ kind: "list", entries: list.entries as Any[] });
        return;
      }
      setRes({
        kind: "trouble",
        text: "Couldn't play this address. Check it's a stream link (often ending .mp3, .aac or .m3u8), or search the directory instead.",
        why: r.probe.error,
        url,
      });
    } finally {
      setChecking(false);
    }
  };
  const run = () => void check(pasted ?? text);
  return (
    <>
      <Button size="sm" variant="ghost" icon="back" onClick={onBack}>
        Stations from around the world
      </Button>
      <h1 className="inet-h1 inet-h1-sub">Paste a link</h1>
      <p className="inet-lead">
        On a station's website, “Listen live” often opens its address. Paste it here; a playlist
        works too. Wavescribe checks that it plays.
      </p>
      <div className="inet-find">
        <Input
          ref={field}
          type="url"
          value={text}
          placeholder="https://…"
          aria-label="A station's link, or a playlist"
          className="inet-q mono"
          onChange={(e) => {
            setText(e.target.value);
            setPasted(null);
          }}
          onPaste={(e) => {
            const t = e.clipboardData.getData("text");
            if (linkKind(t) !== "text") return;
            e.preventDefault();
            setPasted(t);
            setText(t.trim().split(/\r?\n/)[0]);
            void check(t);
          }}
          onKeyDown={(e) => {
            if (e.key === "Enter") run();
          }}
        />
        <Button variant="primary" busy={checking} disabled={!text.trim()} onClick={run}>
          Check
        </Button>
      </div>
      {pasted && (
        <p className="inet-src">
          A playlist was pasted: {pasted.trim().split(/\r?\n/).length} lines.
        </p>
      )}
      <div role="status" className="inet-result">
        {checking && <p className="inet-src">Checking that it plays…</p>}
        {res?.kind === "plays" && (
          <div className="inet-found">
            <p className="inet-plays">
              <Tag tone="good">plays</Tag>
              {res.probe.title && <b dir="auto">“{res.probe.title}”</b>}
              <span>{formatWords(res.probe.codec, res.probe.bitrate_kbps, res.probe.is_hls)}</span>
            </p>
            <div className="card-acts">
              <HearButton url={res.url} name={res.probe.title || siteOf(res.url)} primary />
              <KeepButton
                st={{ name: res.probe.title || "", url: res.url, hls: res.probe.is_hls }}
                kept={keptAt(res.url, kept)}
                onKept={onKept}
                size="md"
              />
            </div>
            <p className="inet-src">
              Add as a station asks its name and the language it speaks, then writes it down from
              then on.
            </p>
          </div>
        )}
        {res?.kind === "list" && (
          <>
            <p className="inet-src">
              A playlist of{" "}
              {res.entries.length === 1 ? "one station" : `${res.entries.length} stations`}:
            </p>
            <ul className="inet-rows">
              {res.entries.map((e, i) => (
                <Row
                  key={`${e.url}-${i}`}
                  st={{ name: e.name || siteOf(e.url), url: e.url, hls: e.hls }}
                  kept={keptAt(e.url, kept)}
                  onKept={onKept}
                />
              ))}
            </ul>
          </>
        )}
        {res?.kind === "trouble" && (
          <div className="m-trouble inet-trouble" role="alert">
            <p>{res.text}</p>
            {res.why && (
              <details className="m-why">
                <summary>Details</summary>
                <p className="mono">{res.why}</p>
              </details>
            )}
            {res.url && (
              <div className="card-acts">
                <Button
                  size="sm"
                  variant="secondary"
                  onClick={() => openKeep({ address: res.url!, checked: true }, { onKept })}
                >
                  Add it anyway
                </Button>
              </div>
            )}
          </div>
        )}
      </div>
      <h2 className="inet-h2">Other ways</h2>
      <ul className="inet-rows inet-other">
        <li className="inet-row">
          <div className="inet-pick">
            <span className="inet-name">Another Wavescribe</span>
            <span className="inet-meta">
              Read the stations another Wavescribe writes down: its text comes here, no sound
              crosses.
            </span>
          </div>
          <div className="inet-acts">
            <Button
              size="sm"
              variant={other ? "secondary" : "ghost"}
              icon={other ? "close" : "link"}
              aria-expanded={other}
              onClick={() => setOther(!other)}
            >
              {other ? "Close" : "Connect"}
            </Button>
          </div>
          {other && (
            <div className="inet-inline">
              <RemoteMode />
            </div>
          )}
        </li>
      </ul>
    </>
  );
}
