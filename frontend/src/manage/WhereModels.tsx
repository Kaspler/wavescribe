// Settings → Languages, "Where models run": where each job's model runs, one line each in the
// common case ("Runs on this Mac"), everything else one tap deeper, in place. Today only the
// assistant can run elsewhere (src/wavescribe/outside/): in a model program on this Mac, on another
// computer of the person's, or on an online service with their key. The key is written here and
// never read back: only where it is kept and its last four characters. What may go online is set
// per kind of radio, and turning a kind on asks for that kind's own confirmation (the one tick).
import { useEffect, useState } from "react";
import {
  ActButton,
  Button,
  Check,
  Field,
  Input,
  Section,
  Select,
  Switch,
  Tag,
  cx,
  toast,
} from "../components/ui";
import { Icon } from "../components/Icon";
import type { SetJob } from "../lib/api-types";
import { ApiError, type Any, type V1Ask, v1 } from "../lib/http";
import { jobLong } from "../lib/limits";
import { usePoll } from "../lib/poll";
import { ConfirmTick, ConfirmedLine } from "./Confirm";
import { kindLabel, kindName } from "../lib/kinds";
import { S } from "../lib/live";
import { type Ask, type Confirmations, askFor, askOf, takingBack } from "./confirmWords";
import {
  type ClassRow,
  type Found,
  type JobStatus,
  type Place,
  type Tested,
  PLACES,
  RUN_HASH,
  hostOf,
  isPlain,
  keyWhere,
  lineOf,
  placeOf,
  testWords,
} from "../lib/jobs";
import "./jobs.css";

/** The job this screen sets, as /api/v1/jobs/{job} names it. */
const ASSISTANT = { params: { job: "assistant" } } as const;

interface JobsView {
  jobs: Record<string, JobStatus>;
  programs: { id: string; name: string; note?: string | null }[];
  classes: Record<string, ClassRow>;
  /** The server's explanation of what going online means for the kinds that may (ONLINE_WARNING),
   * shown once above their switches; the page writes it no other way. */
  online_warning?: string;
}

/** `builtIn`: the built-in model's name, where the page knows it. */
export function WhereModels({ builtIn }: { builtIn?: string | null }) {
  const jobs = usePoll(async () => (await v1("GET", "/api/v1/jobs")) as unknown as JobsView, null);
  const confs = usePoll(
    async () => (await v1("GET", "/api/v1/radio/confirmations")) as unknown as Confirmations,
    null,
  );
  const reload = async () => {
    await Promise.all([jobs.reload(), confs.reload()]);
  };
  const v = jobs.data;
  const s = v?.jobs?.assistant;
  const arrived = !!s && location.hash === RUN_HASH;
  useEffect(() => {
    if (arrived) document.getElementById("mod-run")?.scrollIntoView({ block: "start" });
  }, [arrived]);
  // A server from before this has nothing to show here: the section isn't drawn.
  if (!v && jobs.error && /^404\b|not found/i.test(jobs.error)) return null;
  return (
    <Section
      id="mod-run"
      title="Where models run"
      description="Every model runs on this Mac unless you choose otherwise. The assistant can also run in a model program you already have, on another computer of yours, or on an online service with your own key."
    >
      {!v || !s ? (
        <p className="m-loading">
          {jobs.error ? `Couldn't load where models run: ${jobs.error}` : "Loading…"}
        </p>
      ) : (
        <div className="jb-jobs">
          <AssistantRow s={s} v={v} confs={confs.data} builtIn={builtIn ?? null} reload={reload} />
          <div className="jb-job">
            <p className="jb-name">Translation and speech recognition</p>
            <p className="jb-where jb-fixed">Always on this Mac.</p>
          </div>
        </div>
      )}
    </Section>
  );
}

function AssistantRow({
  s,
  v,
  confs,
  builtIn,
  reload,
}: {
  s: JobStatus;
  v: JobsView;
  confs: Confirmations | null;
  builtIn: string | null;
  reload: () => Promise<void>;
}) {
  const [open, setOpen] = useState(false);
  const [kinds, setKinds] = useState(false);
  const [tested, setTested] = useState<Tested | null>(null);
  const line = lineOf(s, s.built_in_available ? builtIn || "" : null);
  const goes = goesWords(v.classes, confs);
  const test = async () => {
    setTested((await v1("POST", "/api/v1/jobs/{job}/test", ASSISTANT)) as Tested);
    await reload();
  };
  return (
    <div className="jb-job">
      <p className="jb-name">
        The assistant<small>Questions, summaries, rules in words, alert checks</small>
      </p>
      <div className="jb-where">
        <p className={cx("jb-line", line.trouble && "is-trouble")}>
          <Icon name={line.icon} />
          <span>
            <b>{line.head}</b>
            {line.rest}
            {line.untested && (
              <>
                {" "}
                <Tag tone="muted">Not tested by Wavescribe</Tag>
              </>
            )}
          </span>
        </p>
        {s.leaves && (
          <p className="jb-sub">
            It gets only what Wavescribe hears on {goes}.{" "}
            <button
              type="button"
              className="cf-link"
              aria-expanded={kinds}
              onClick={() => setKinds(!kinds)}
            >
              What may go online
            </button>
          </p>
        )}
        {s.key && !open && (
          <p className="jb-sub">
            Your key is kept {keyWhere(s.key)}
            {s.key.ends ? (
              <>
                , ending <span className="mono">{s.key.ends}</span>
              </>
            ) : (
              ""
            )}
            .
          </p>
        )}
        {s.error && <p className="jb-sub is-trouble">{s.error}</p>}
        {tested && !open && <Result t={tested} />}
      </div>
      <div className="jb-acts">
        {(s.state === "on_built_in" || s.state === "not_running" || s.remote) && (
          <ActButton size="sm" variant="secondary" run={test}>
            Test now
          </ActButton>
        )}
        <Button
          size="sm"
          variant="ghost"
          aria-expanded={open}
          onClick={() => {
            setOpen(!open);
            setKinds(false);
            setTested(null);
          }}
        >
          {open ? "Close" : "Change…"}
        </Button>
      </div>
      {kinds && !open && (
        <div className="jb-deeper">
          <KindsOnline
            classes={v.classes}
            warning={v.online_warning}
            confs={confs}
            reload={reload}
          />
        </div>
      )}
      {open && (
        <div className="jb-deeper">
          <Change
            s={s}
            v={v}
            confs={confs}
            builtIn={builtIn}
            reload={reload}
            close={() => setOpen(false)}
          />
        </div>
      )}
    </div>
  );
}

/** What goes to a model off this Mac, in words: broadcast radio, and the kinds the person allowed. */
function goesWords(classes: Record<string, ClassRow>, confs: Confirmations | null): string {
  const names = Object.keys(classes)
    .filter((c) => classes[c]?.online)
    .map((c) => nameOf(c, confs));
  return names.length < 2
    ? names.join("") || nameOf("broadcast", confs)
    : `${names.slice(0, -1).join(", ")} and ${names[names.length - 1]}`;
}

/** A kind's name in a sentence, from the server's table (lib/kinds.ts); an older server's
 * confirmations name it otherwise. */
const nameOf = (cls: string, confs: Confirmations | null) =>
  kindName(S.kindNames, cls, confs?.kinds?.[cls]?.name);

const PLACE_WORDS: Record<
  Place,
  {
    icon: "laptop" | "terminal" | "network" | "globe";
    title: string;
    says: (builtIn: string | null, ok: boolean) => string;
  }
> = {
  built_in: {
    icon: "laptop",
    title: "On this Mac, in the built-in model",
    says: (b, ok) =>
      ok
        ? `${b ? `${b}, downloaded. ` : ""}Nothing leaves this Mac.`
        : "Not downloaded yet: download a model that answers under This machine.",
  },
  program: {
    icon: "terminal",
    title: "In a model program on this Mac",
    says: () =>
      "Ollama, LM Studio, the llama.cpp server and others you already run. Wavescribe only asks it for answers: it never starts, installs or changes anything in it. Nothing leaves this Mac when the program runs the model here.",
  },
  mine: {
    icon: "network",
    title: "On another computer of yours",
    says: () =>
      "A model program on your own network, at an address like 192.168.1.20 or a name ending .local. It gets only what may go online.",
  },
  online: {
    icon: "globe",
    title: "On an online service",
    says: () =>
      "A service that answers the common chat format, with your own key. It gets only what may go online. Its terms, and what it costs, are between you and whoever provides it.",
  },
};

function Change({
  s,
  v,
  confs,
  builtIn,
  reload,
  close,
}: {
  s: JobStatus;
  v: JobsView;
  confs: Confirmations | null;
  builtIn: string | null;
  reload: () => Promise<void>;
  close: () => void;
}) {
  const was = placeOf(s);
  const [place, setPlace] = useState<Place>(was);
  const [address, setAddress] = useState(s.address || "");
  const [model, setModel] = useState(s.model || "");
  const [program, setProgram] = useState(s.program || "generic");
  const [plain, setPlain] = useState(!!s.plain_http);
  const [fallback, setFallback] = useState<"built_in" | "none">(
    s.built_in_available ? s.fallback || "built_in" : "none",
  );
  const [key, setKey] = useState(""); // typed only: never filled from the server, cleared once kept
  const [replacing, setReplacing] = useState(false);
  const [found, setFound] = useState<Found[] | null>(null);
  const [typing, setTyping] = useState(was === "program");
  const [result, setResult] = useState<Tested | string | null>(null);
  const [warning, setWarning] = useState<string | null>(null);
  const choose = (p: Place) => {
    setPlace(p);
    setResult(null);
    setWarning(null);
    const same = p === was;
    setAddress(same ? s.address || "" : "");
    setModel(same ? s.model || "" : "");
    setProgram(same ? s.program || "generic" : p === "online" ? "generic" : "ollama");
    setTyping(same && p === "program");
    setFound(null);
    setKey("");
    setReplacing(false);
  };
  const plainHere = place === "mine" && isPlain(address);
  // A kept key is for the host it was kept for: shown while the address still leads there.
  const kept = s.key && place === was && hostOf(address) === hostOf(s.address) ? s.key : null;
  const look = async () => {
    const r = (await v1("POST", "/api/v1/programs/look")) as unknown as { programs: Found[] };
    setFound(r.programs);
    if (r.programs[0]) pick(r.programs[0], r.programs[0].models[0] || "");
  };
  const pick = (f: Found, m: string) => {
    setAddress(f.address);
    setProgram(f.program || "generic");
    setModel(m);
    setTyping(false);
  };
  const use = async () => {
    setResult(null);
    setWarning(null);
    const sendsKey = !!key.trim() && place !== "built_in" && !plainHere;
    const long =
      place === "built_in"
        ? null
        : jobLong(address.trim(), model.trim(), sendsKey ? key.trim() : null);
    if (long) {
      setResult(long);
      return;
    }
    try {
      const body: V1Ask<SetJob>["body"] =
        place === "built_in"
          ? { source: "built_in" }
          : {
              source: place === "online" ? "online" : "program",
              address: address.trim(),
              model: model.trim(),
              program: place === "online" ? "generic" : program,
              mine: place === "mine",
              plain_http: plainHere && plain,
              fallback,
            };
      const st = (await v1("POST", "/api/v1/jobs/{job}", { ...ASSISTANT, body })) as JobStatus;
      if (st.warning) setWarning(st.warning);
      if (sendsKey) {
        await v1("POST", "/api/v1/jobs/{job}/key", { ...ASSISTANT, body: { key: key.trim() } });
      }
      setKey("");
      setReplacing(false);
      const t = (await v1("POST", "/api/v1/jobs/{job}/test", ASSISTANT)) as Tested;
      setResult(t);
      await reload();
      if (place === "built_in" && t.ok) close();
    } catch (e) {
      setResult((e as Error).message);
    }
  };
  const forget = async () => {
    try {
      await v1("DELETE", "/api/v1/jobs/{job}/key", ASSISTANT);
      toast("Key forgotten");
      await reload();
    } catch (e) {
      toast((e as Error).message, true);
    }
  };
  const ok = !!s.built_in_available;
  return (
    <>
      <fieldset className="jb-places">
        <legend>Where it runs</legend>
        {PLACES.map((p) => (
          <label key={p} className={cx("jb-place", place === p && "is-on")}>
            <input
              type="radio"
              name="jb-place"
              value={p}
              checked={place === p}
              onChange={() => choose(p)}
            />
            <Icon name={PLACE_WORDS[p].icon} />
            <span className="jb-place-t">{PLACE_WORDS[p].title}</span>
            <span className="jb-place-d">{PLACE_WORDS[p].says(builtIn, ok)}</span>
          </label>
        ))}
      </fieldset>

      {place === "program" && (
        <div className="jb-look">
          <div className="jb-row">
            <ActButton size="sm" variant="secondary" icon="search" run={look}>
              {found ? "Look again" : "Look for programs on this Mac"}
            </ActButton>
            {!typing && (
              <button type="button" className="cf-link" onClick={() => setTyping(true)}>
                Type its address instead
              </button>
            )}
          </div>
          <p className="field-hint">
            Asks this Mac's usual ports whether a model program answers (
            {v.programs
              .filter((p) => p.id !== "generic")
              .map((p) => p.name)
              .join(", ")}
            ), only when you press this.
          </p>
          {found &&
            (found.length ? (
              <div className="jb-found" role="radiogroup" aria-label="Programs found on this Mac">
                {found.map((f) => (
                  <div
                    key={f.address}
                    className={cx("jb-found-row", address === f.address && "is-on")}
                  >
                    <label className="jb-found-name">
                      <input
                        type="radio"
                        name="jb-found"
                        checked={address === f.address}
                        onChange={() => pick(f, f.models[0] || "")}
                      />
                      <span>
                        <b>{f.name}</b>
                        {f.version ? <span className="num"> {f.version}</span> : null}
                        <small>
                          <span className="mono">
                            {hostOf(f.address)}
                            {portOf(f.address)}
                          </span>{" "}
                          · {f.models.length} model{f.models.length === 1 ? "" : "s"} · not tested
                          by Wavescribe
                        </small>
                      </span>
                    </label>
                    {address === f.address && f.models.length > 0 && (
                      <Select
                        aria-label={`${f.name}'s model`}
                        value={model}
                        onChange={(e) => setModel(e.target.value)}
                        options={f.models.map((m) => [m, m] as [string, string])}
                      />
                    )}
                    {address === f.address && f.note && <p className="field-hint">{f.note}</p>}
                  </div>
                ))}
              </div>
            ) : (
              <p className="field-hint">
                No model program answers on this Mac now. Start yours and look again, or type its
                address.
              </p>
            ))}
        </div>
      )}

      {(place === "mine" || (place === "program" && typing)) && (
        <div className="jb-fields">
          <Field label="Program">
            <Select
              value={program}
              onChange={(e) => setProgram(e.target.value)}
              options={v.programs.map(
                (p) =>
                  [p.id, p.id === "generic" ? "Another model program" : p.name] as [string, string],
              )}
            />
          </Field>
          <Field label="Model" hint="As the program names it.">
            <Input
              className="mono"
              value={model}
              onChange={(e) => setModel(e.target.value)}
              spellCheck={false}
              autoComplete="off"
            />
          </Field>
          <Field
            wide
            label="Address"
            hint={
              place === "mine"
                ? "An address on your own network. https:// if that computer offers it."
                : "Where the program answers on this Mac."
            }
          >
            <Input
              className="mono"
              value={address}
              onChange={(e) => setAddress(e.target.value)}
              placeholder={
                place === "mine" ? "https://192.168.1.20:1234/v1" : "http://127.0.0.1:11434/v1"
              }
              spellCheck={false}
              autoComplete="off"
            />
          </Field>
          {plainHere && (
            <div className="jb-wide jb-plain">
              <p className="jb-warn">
                <Icon name="warn" />
                <span>
                  Plain http: anyone on your network can read what is sent to {hostOf(address)}, and
                  no key is sent with it. Use https:// if that computer offers it.
                </span>
              </p>
              <Check checked={plain} onChange={setPlain}>
                Send it over plain http anyway
              </Check>
            </div>
          )}
        </div>
      )}

      {place === "online" && (
        <div className="jb-fields">
          <Field
            wide
            label="Address"
            hint="The service's https:// address for the common chat format."
          >
            <Input
              className="mono"
              value={address}
              onChange={(e) => setAddress(e.target.value)}
              placeholder="https://api.example.net/v1"
              spellCheck={false}
              autoComplete="off"
            />
          </Field>
          <Field label="Model" hint="As the service names it.">
            <Input
              className="mono"
              value={model}
              onChange={(e) => setModel(e.target.value)}
              spellCheck={false}
              autoComplete="off"
            />
          </Field>
        </div>
      )}

      {(place === "online" || (place === "mine" && !plainHere)) && (
        <Field
          label={place === "online" ? "Key" : "Key (if it asks for one)"}
          hint={`${kept && !replacing ? "" : "Kept in this Mac's Keychain. "}Sent only to ${hostOf(address) || "its address"}, and never shown again, here or anywhere else: only its last four characters.`}
        >
          {kept && !replacing ? (
            <span className="jb-key">
              <span className="jb-dots" aria-hidden="true">
                ••••••••
              </span>
              {kept.ends && <span className="mono">{kept.ends}</span>}
              <span className="cf-by">{keyWhere(kept)}</span>
              {kept.where !== "environment" && (
                <>
                  <button type="button" className="cf-link" onClick={() => setReplacing(true)}>
                    Replace
                  </button>
                  <button type="button" className="cf-link" onClick={forget}>
                    Forget
                  </button>
                </>
              )}
            </span>
          ) : (
            <span className="jb-key-new">
              <Input
                type="password"
                value={key}
                onChange={(e) => setKey(e.target.value)}
                placeholder="Paste the key"
                autoComplete="off"
                spellCheck={false}
                aria-label="Key"
              />
              {kept && (
                <Button
                  size="sm"
                  variant="ghost"
                  onClick={() => {
                    setReplacing(false);
                    setKey("");
                  }}
                >
                  Keep the old one
                </Button>
              )}
            </span>
          )}
        </Field>
      )}

      {place !== "built_in" && (
        <fieldset className="jb-radios">
          <legend className="field-label">When it fails</legend>
          <label>
            <input
              type="radio"
              name="jb-fb"
              checked={fallback === "built_in"}
              disabled={!ok}
              onChange={() => setFallback("built_in")}
            />
            <span>
              The built-in model answers meanwhile
              {!ok && <span className="cf-by"> (no built-in model is downloaded)</span>}
            </span>
          </label>
          <label>
            <input
              type="radio"
              name="jb-fb"
              checked={fallback === "none"}
              onChange={() => setFallback("none")}
            />
            <span>Nothing answers until it's back</span>
          </label>
          <p className="field-hint">
            Either way, this line says why it failed, and a job a minute later tries it again.
          </p>
        </fieldset>
      )}

      {(place === "mine" || place === "online" || (place === "program" && s.remote)) && (
        <KindsOnline classes={v.classes} warning={v.online_warning} confs={confs} reload={reload} />
      )}

      <div className="jb-row">
        <ActButton variant="primary" run={use}>
          {place === "built_in"
            ? "Use the built-in model"
            : place === was
              ? "Save and test"
              : "Use it"}
        </ActButton>
        <Button variant="ghost" onClick={close}>
          Cancel
        </Button>
      </div>
      {warning && (
        <p className="jb-warn">
          <Icon name="warn" />
          <span>{warning}</span>
        </p>
      )}
      {typeof result === "string" ? (
        <p className="jb-result is-trouble" role="alert">
          <Icon name="warn" />
          <span>{result}</span>
        </p>
      ) : (
        result && <Result t={result} />
      )}
    </>
  );
}

const portOf = (address: string) => {
  const m = /:(\d+)(?:\/|$)/.exec(address.replace(/^[a-z]+:\/\//i, ""));
  return m ? `:${m[1]}` : "";
};

function Result({ t }: { t: Tested }) {
  return (
    <p className={cx("jb-result", t.ok ? "is-ok" : "is-trouble")} role="status">
      <Icon name={t.ok ? "check" : "warn"} />
      <span>
        {testWords(t)}
        {t.code === "terms" && (
          <>
            {" "}
            <a className="cf-link" href="#/terms">
              Read the terms
            </a>
          </>
        )}
      </span>
    </p>
  );
}

/** What may go to a model off this Mac, per kind of radio: broadcast always; every other kind only
 * when switched on (off by default), which asks for that kind's own confirmation (send_out)
 * first, unticked, in the server's words, with that kind's own warning beside its switch. A
 * kind with nothing of it to send says so as a fact (the server's `note`). */
function KindsOnline({
  classes,
  warning,
  confs,
  reload,
}: {
  classes: Record<string, ClassRow>;
  warning?: string;
  confs: Confirmations | null;
  reload: () => Promise<void>;
}) {
  const [asking, setAsking] = useState<{ cls: string; ask: Ask } | null>(null);
  const [said, setSaid] = useState<string | null>(null);
  // Switching a kind on asks for its own confirmation first, unticked, when it isn't given yet;
  // the server refuses without it too (code unconfirmed, act send_out), and its sentence is asked.
  const send = async (cls: string, on: boolean) => {
    await v1("POST", "/api/v1/online/{cls}", { params: { cls }, body: { on } });
    setAsking(null);
    await reload();
  };
  const flip = async (cls: string, on: boolean) => {
    setSaid(null);
    const given = classes[cls]?.confirmed ?? !!confs?.kinds?.[cls]?.acts?.send_out;
    const first = on && !given ? askFor(confs, cls, "send_out") : null;
    if (first) {
      setAsking({ cls, ask: first });
      return;
    }
    try {
      await send(cls, on);
    } catch (e) {
      const ask = on && e instanceof ApiError ? askOf((e as ApiError).data as Any) : null;
      if (ask) setAsking({ cls, ask });
      else toast((e as Error).message, true);
    }
  };
  return (
    <div className="jb-kinds">
      <h4>What may go online</h4>
      {/* Said once: the line for all kinds only where no kind brings its own beside its switch. */}
      {warning && !Object.values(classes).some((r) => r?.switchable && r?.warning) && (
        <p className="jb-kinds-warn">{warning}</p>
      )}
      <ul>
        {Object.keys(classes).map((cls) => {
          const row = classes[cls];
          const given = confs?.kinds?.[cls]?.acts?.send_out ?? null;
          return (
            <li key={cls} className="jb-kind">
              <span className="jb-kind-n">
                {kindLabel(S.kindNames, cls, confs?.kinds?.[cls]?.name)}
              </span>
              {!row.switchable && row.online ? (
                <span className="jb-kind-v">Always goes</span>
              ) : !row.switchable ? (
                <span className="jb-kind-v">Stays on this Mac</span>
              ) : (
                <Switch
                  checked={row.online || !!row.waits}
                  onChange={(on) => flip(cls, on)}
                  label={
                    row.online ? "Goes" : row.waits ? "Waits for your confirmation" : "Stays here"
                  }
                />
              )}
              {row.waits && asking?.cls !== cls && askFor(confs, cls, "send_out") && (
                <div className="cf-ask">
                  <p className="jb-kind-v">
                    Switched on, but the confirmation was taken back: it stays here until you give
                    it again.
                  </p>
                  <ConfirmTick
                    ask={askFor(confs, cls, "send_out")!}
                    onChanged={reload}
                    warning={false}
                  />
                </div>
              )}
              {row.note && <p className="jb-kind-v jb-kind-note">{row.note}</p>}
              {row.switchable && row.warning && (
                <p className="jb-kinds-warn jb-kind-warn">{row.warning}</p>
              )}
              {asking?.cls === cls && (
                <div className="cf-ask">
                  <ConfirmTick
                    ask={asking.ask}
                    then={() => send(cls, true)}
                    onChanged={reload}
                    warning={false}
                  />
                  <button type="button" className="cf-link" onClick={() => setAsking(null)}>
                    Not now: it stays here
                  </button>
                </div>
              )}
              {row.switchable && given && (
                <ul className="cf-givens">
                  <ConfirmedLine
                    kind={cls}
                    act="send_out"
                    given={given}
                    back={takingBack(confs, cls, "send_out")}
                    onChanged={async (w) => {
                      setSaid(w);
                      await reload();
                    }}
                  />
                </ul>
              )}
            </li>
          );
        })}
      </ul>
      {said && (
        <p className="cf-said" role="status">
          {said}
        </p>
      )}
      <p className="field-hint">
        What's sent to another computer or online. A question leaves out the stations that may not
        go, and its answer says which; a summary lists them as not read; a rule in words about one
        runs on the built-in model, or not at all when there's none.
      </p>
    </div>
  );
}
