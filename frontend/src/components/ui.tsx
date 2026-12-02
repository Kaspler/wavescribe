// The page's controls. Standard web controls, drawn in Wavescribe's tokens (ui.css).
import {
  type ButtonHTMLAttributes,
  type InputHTMLAttributes,
  type ReactNode,
  type SelectHTMLAttributes,
  type TextareaHTMLAttributes,
  forwardRef,
  useEffect,
  useId,
  useRef,
  useState,
} from "react";
import { emit, useTopics } from "../lib/store";
import { findLangs, langName, langNameEn, resolveLang } from "../lib/lang";
import { type Need, needAt } from "../lib/needs";
import type { Lamp as LampState } from "../lib/station";
import { Icon, type IconName } from "./Icon";
import { waitsForTerms } from "../lib/waitsForTerms";
import { type PickOption, findPicks, folded } from "../lib/pick";
export type { PickOption } from "../lib/pick";
export { findPicks } from "../lib/pick";

const cx = (...c: (string | false | null | undefined)[]) => c.filter(Boolean).join(" ");
export { cx };

type Variant = "primary" | "secondary" | "ghost" | "danger" | "band";
export interface ButtonProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: Variant;
  size?: "sm" | "md";
  icon?: IconName;
  busy?: boolean;
}
export const Button = forwardRef<HTMLButtonElement, ButtonProps>(function Button(
  {
    variant = "secondary",
    size = "md",
    icon,
    busy,
    className,
    children,
    type = "button",
    disabled,
    ...rest
  },
  ref,
) {
  return (
    <button
      ref={ref}
      type={type}
      className={cx(
        "btn",
        `btn-${variant}`,
        `btn-${size}`,
        busy && "is-busy",
        !children && "btn-icon",
        className,
      )}
      disabled={disabled || busy}
      aria-busy={busy || undefined}
      {...rest}
    >
      {icon && <Icon name={icon} size={size === "sm" ? 14 : 16} />}
      {children}
    </button>
  );
});

/** A link styled as a button. */
export function LinkButton({
  href,
  children,
  icon,
  variant = "secondary",
  size = "md",
  ...rest
}: {
  href: string;
  children: ReactNode;
  icon?: IconName;
  variant?: Variant;
  size?: "sm" | "md";
  target?: string;
  download?: boolean;
}) {
  return (
    <a
      className={cx("btn", `btn-${variant}`, `btn-${size}`)}
      href={href}
      {...rest}
      rel={rest.target ? "noopener" : undefined}
    >
      {icon && <Icon name={icon} size={size === "sm" ? 14 : 16} />}
      {children}
    </a>
  );
}

/** An indicator lamp. Shape carries the state as well as colour: a filled lamp is on air, a
 * ring is on air with nothing to transcribe, an empty socket is off. */
export function Lamp({
  state,
  onBand = false,
  label,
}: {
  state: LampState;
  onBand?: boolean;
  label?: string;
}) {
  return (
    <span
      className={cx("lamp", `lamp-${state}`, onBand && "on-band")}
      role={label ? "img" : undefined}
      aria-label={label}
      aria-hidden={label ? undefined : true}
    />
  );
}

export const Kbd = ({ children }: { children: ReactNode }) => <kbd className="kbd">{children}</kbd>;

export interface SegOption<T extends string> {
  value: T;
  label: ReactNode;
  name?: string; // accessible name when the label is visual
}
export function Segmented<T extends string>({
  options,
  value,
  onChange,
  label,
}: {
  options: SegOption<T>[];
  value: T;
  onChange: (v: T) => void;
  label: string;
}) {
  return (
    <div className="seg" role="group" aria-label={label}>
      {options.map((o) => (
        <button
          key={o.value}
          type="button"
          aria-pressed={o.value === value}
          aria-label={o.name}
          onClick={() => onChange(o.value)}
        >
          {o.label}
        </button>
      ))}
    </div>
  );
}

export function Check({
  checked,
  onChange,
  children,
  disabled,
}: {
  checked: boolean;
  onChange: (v: boolean) => void;
  children: ReactNode;
  disabled?: boolean;
}) {
  return (
    <label className={cx("check", disabled && "is-disabled")}>
      <input
        type="checkbox"
        checked={checked}
        disabled={disabled}
        onChange={(e) => onChange(e.target.checked)}
      />
      <span className="check-box" aria-hidden="true">
        <Icon name="check" size={12} />
      </span>
      <span>{children}</span>
    </label>
  );
}

/** An on/off switch with a visible label or an accessible one. */
export function Switch({
  checked,
  onChange,
  label,
  hideLabel,
}: {
  checked: boolean;
  onChange: (v: boolean) => void;
  label: string;
  hideLabel?: boolean;
}) {
  return (
    <label className="switch">
      <input
        type="checkbox"
        role="switch"
        checked={checked}
        onChange={(e) => onChange(e.target.checked)}
        aria-label={hideLabel ? label : undefined}
      />
      <span className="switch-track" aria-hidden="true">
        <span className="switch-knob" />
      </span>
      {!hideLabel && <span>{label}</span>}
    </label>
  );
}

export function Field({
  label,
  hint,
  children,
  wide,
  id,
  need,
  told,
}: {
  label: ReactNode;
  hint?: ReactNode;
  children: ReactNode;
  wide?: boolean;
  id?: string;
  /** Still unanswered (lib/needs.ts): marked Needed, with what it needs said under it. */
  need?: Need | null;
  /** The form's button was pressed meanwhile: what it needs is said as a problem. */
  told?: boolean;
}) {
  const auto = useId();
  const hintId = hint ? `${id || auto}-hint` : undefined;
  return (
    <div className={cx("field", wide && "field-wide", need && "is-needed")} data-need={need?.id}>
      <label className="field-label" htmlFor={id}>
        {label}
        {need && <span className="field-need">Needed</span>}
      </label>
      {children}
      {need && <NeedLine need={need} told={told} />}
      {hint && (
        <p className="field-hint" id={hintId}>
          {hint}
        </p>
      )}
    </div>
  );
}

/** What an unanswered question needs, in words: calm until the form's button is pressed, then
 * said as a problem (and read out). */
export function NeedLine({ need, told }: { need: Need; told?: boolean }) {
  return (
    <p
      className={cx("need-line", told && "is-told")}
      id={`${need.id}-need`}
      role={told ? "alert" : undefined}
    >
      <Icon name={told ? "warn" : "info"} size={14} />
      <span>{need.say}</span>
    </p>
  );
}

/** A form whose button is never greyed out for want of an answer (lib/needs.ts): `need(id)` for
 * each question's Field, `told` once the button was pressed, and `press(run)`, which, while
 * anything is missing, goes to the first question and says it there instead of running. */
export function useNeeds(missing: readonly Need[]) {
  const [told, setTold] = useState(false);
  const press = (run: () => unknown) => async () => {
    const first = missing[0];
    if (first) {
      setTold(true);
      if (!goToNeed(first.id)) toast(first.say, true);
      return;
    }
    await run();
  };
  return { told, need: (id: string) => needAt(missing, id), press };
}

/** Moves to the question asked at `id` (its `data-need`): opens the fold it is in, brings it into
 * view and focuses its first control. False when no such question is on the page. */
export function goToNeed(id: string): boolean {
  const box = document.querySelector<HTMLElement>(`[data-need="${CSS.escape(id)}"]`);
  if (!box) return false;
  const fold = box.closest("details");
  if (fold && !fold.open) fold.open = true;
  const still = matchMedia("(prefers-reduced-motion: reduce)").matches;
  box.scrollIntoView({ block: "nearest", behavior: still ? "auto" : "smooth" });
  const control = box.querySelector<HTMLElement>(
    "input:not([disabled]), select:not([disabled]), textarea:not([disabled]), button:not([disabled])",
  );
  (control || box).focus({ preventScroll: true });
  return true;
}

/** What was pressed for meanwhile, by the id of what it needs: told as a problem from then on
 * (NeedTick). */
export function useTold() {
  const [told, setTold] = useState<{ id: string; n: number } | null>(null);
  return {
    told: told?.id ?? null,
    /** Moves to what `id` needs (its `data-need`), where it is on the page, and says it there. */
    tell: (id: string) => {
      setTold((t) => ({ id, n: (t?.n ?? 0) + 1 }));
      goToNeed(id);
    },
    is: (id: string) => told?.id === id,
    /** The key of `id`'s need line: new with each press, so a screen reader reads it out again,
     * and already where it is calm before the press. */
    key: (id: string) => (told?.id === id ? `told-${told.n}` : "calm"),
  };
}
export type Told = ReturnType<typeof useTold>;

/** The person's own tick, never ticked for them: the one tick for a confirmation, wherever it is
 * asked. Where a button waits for it (`told`, from useTold), it is marked as needed while it isn't
 * given, and once that button was pressed, `say` is said under it, read out; the button is never
 * greyed out for it. Without `told`, ticking it is the act itself. */
export function NeedTick({
  id,
  checked,
  onChange,
  told,
  say,
  children,
  disabled,
}: {
  id: string;
  checked: boolean;
  onChange: (v: boolean) => void;
  told?: Told;
  say?: string;
  children: ReactNode;
  disabled?: boolean;
}) {
  const needed = !!told && !checked;
  return (
    <div className={cx("need-tick", needed && "is-needed")} data-need={needed ? id : undefined}>
      <Check checked={checked} onChange={onChange} disabled={disabled}>
        {children}
      </Check>
      {needed && say && told.is(id) && <NeedLine key={told.key(id)} need={{ id, say }} told />}
    </div>
  );
}

export const Input = forwardRef<HTMLInputElement, InputHTMLAttributes<HTMLInputElement>>(
  function Input({ className, ...rest }, ref) {
    return <input ref={ref} className={cx("input", className)} {...rest} />;
  },
);
export const Textarea = forwardRef<
  HTMLTextAreaElement,
  TextareaHTMLAttributes<HTMLTextAreaElement>
>(function Textarea({ className, ...rest }, ref) {
  return <textarea ref={ref} className={cx("input", "textarea", className)} {...rest} />;
});
type Option = string | [string, string];
const optionOf = (o: Option) => {
  const [v, l] = Array.isArray(o) ? o : [o, o];
  return (
    <option key={v} value={v}>
      {l}
    </option>
  );
};
/** `groups`: further options under a heading each, after the plain ones; a group marked
 * `disabled` is shown and can't be chosen, its heading saying why. */
export function Select({
  options,
  groups = [],
  className,
  ...rest
}: SelectHTMLAttributes<HTMLSelectElement> & {
  options: Option[];
  groups?: [string, Option[], { disabled: boolean }?][];
}) {
  return (
    <span className={cx("select", className)}>
      <select {...rest}>
        {options.map(optionOf)}
        {groups
          .filter(([, opts]) => opts.length)
          .map(([label, opts, how]) => (
            <optgroup key={label} label={label} disabled={how?.disabled}>
              {opts.map(optionOf)}
            </optgroup>
          ))}
      </select>
      <Icon name="down" size={14} />
    </span>
  );
}

export type Tone = "neutral" | "good" | "warn" | "accent" | "alert" | "muted";
export const Tag = ({
  tone = "neutral",
  children,
  title,
}: {
  tone?: Tone;
  children: ReactNode;
  title?: string;
}) => (
  <span className={cx("tag", `tag-${tone}`)} title={title}>
    {children}
  </span>
);

/** Several on/off choices as toggle chips. */
export function ChoiceChips({
  options,
  value,
  onChange,
  label,
}: {
  options: (string | [string, string])[];
  value: string[];
  onChange: (v: string[]) => void;
  label: string;
}) {
  return (
    <div className="chips" role="group" aria-label={label}>
      {options.map((o) => {
        const [v, l] = Array.isArray(o) ? o : [o, o];
        const on = value.includes(v);
        return (
          <button
            key={v}
            type="button"
            className="chip chip-toggle"
            aria-pressed={on}
            onClick={() => onChange(on ? value.filter((x) => x !== v) : [...value, v])}
          >
            {on && <Icon name="check" size={12} />}
            {l}
          </button>
        );
      })}
    </div>
  );
}

/** A language, chosen from a list by its name in English or in the language itself, or by its
 * tag; what was typed is kept only when it names one. `options`: the tags offered, most likely
 * first. */
export function LangPicker({
  id,
  value,
  onChange,
  options,
  label,
  placeholder = "Type a language",
  className,
}: {
  id?: string;
  value: string;
  onChange: (tag: string) => void;
  options: string[];
  label?: string;
  placeholder?: string;
  className?: string;
}) {
  const [text, setText] = useState<string | null>(null); // null: not typing, the value's name shows
  const [active, setActive] = useState(0);
  const listId = useId();
  const open = text !== null;
  // The list opened empty offers the other languages; typed text finds the chosen one too, so
  // typing its name again and pressing Enter keeps it rather than picking a cousin.
  const hits = open
    ? findLangs(text, value && !text.trim() ? options.filter((t) => t !== value) : options)
    : [];
  const choose = (tag: string) => {
    setText(null);
    if (tag !== value) onChange(tag);
  };
  const settle = () => {
    if (text === null) return;
    const tag = resolveLang(text, options);
    setText(null);
    if (tag) choose(tag);
    else if (text.trim())
      toast(`No language called "${text.trim()}": choose one from the list`, true);
  };
  return (
    <span className={cx("lang-pick", className)}>
      <input
        id={id}
        className="input"
        role="combobox"
        aria-autocomplete="list"
        aria-label={label}
        autoComplete="off"
        spellCheck={false}
        aria-expanded={hits.length > 0}
        aria-controls={listId}
        aria-activedescendant={hits[active] ? `${listId}-${active}` : undefined}
        value={text ?? (value ? langName(value) : "")}
        placeholder={placeholder}
        onFocus={(e) => e.currentTarget.select()}
        onClick={() => {
          if (text === null) {
            setText("");
            setActive(0);
          }
        }}
        onChange={(e) => {
          setText(e.target.value);
          setActive(0);
        }}
        onBlur={settle}
        onKeyDown={(e) => {
          if (e.key === "ArrowDown" || e.key === "ArrowUp") {
            e.preventDefault();
            if (text === null) setText("");
            else
              setActive((a) =>
                Math.max(0, Math.min(hits.length - 1, a + (e.key === "ArrowDown" ? 1 : -1))),
              );
          } else if (e.key === "Enter" && open) {
            e.preventDefault();
            if (hits[active] && text) choose(hits[active]);
            else settle();
          } else if (e.key === "Escape" && open) {
            e.preventDefault();
            e.stopPropagation(); // closes the list, not the page
            setText(null);
          }
        }}
      />
      {hits.length > 0 && (
        <ul id={listId} role="listbox" className="pop lang-list" aria-label={label}>
          {hits.map((t, i) => (
            <li
              key={t}
              id={`${listId}-${i}`}
              role="option"
              aria-selected={i === active}
              className={cx(i === active && "is-active")}
              onPointerDown={(e) => {
                e.preventDefault();
                choose(t);
              }}
              onPointerEnter={() => setActive(i)}
            >
              <span dir="auto">{langName(t)}</span>
              <span className="lang-tag">{t}</span>
            </li>
          ))}
        </ul>
      )}
    </span>
  );
}

/** One choice from a long list, found by typing (the WAI-ARIA combobox with a list box): letters
 * narrow the list; the arrows move, Enter picks, Escape closes it with the choice as it was. Opened
 * empty, it shows the whole list at the choice. Nothing is chosen by leaving it, except a name
 * typed whole. */
export function ListPick({
  id,
  value,
  onChange,
  options,
  label,
  placeholder,
  none,
  className,
}: {
  id?: string;
  value: string;
  onChange: (v: string) => void;
  options: PickOption[];
  label: string;
  placeholder?: string;
  /** What is said when nothing is found for the text typed. */
  none: (text: string) => string;
  className?: string;
}) {
  const [text, setText] = useState<string | null>(null); // null: closed, the choice's name shows
  const [active, setActive] = useState(0);
  const listId = useId();
  const open = text !== null;
  const hits = open ? findPicks(text, options) : [];
  const chosen = options.find((o) => o.value === value);
  const start = (t: string) => {
    setText(t);
    const h = findPicks(t, options);
    setActive(Math.max(0, t.trim() ? 0 : h.findIndex((o) => o.value === value)));
  };
  useEffect(() => {
    if (open) document.getElementById(`${listId}-${active}`)?.scrollIntoView({ block: "nearest" });
  }, [open, active, listId, text]);
  const choose = (o: PickOption) => {
    setText(null);
    if (o.value !== value) onChange(o.value);
  };
  const leave = () => {
    if (text === null) return;
    const whole = text.trim()
      ? findPicks(text, options).filter((o) =>
          [o.label, ...(o.also ?? [])].some((n) => folded(n) === folded(text)),
        )
      : [];
    if (whole.length === 1) choose(whole[0]);
    else setText(null);
  };
  const said = open
    ? hits.length
      ? `${hits.length} ${hits.length === 1 ? "match" : "matches"}`
      : text.trim()
        ? none(text.trim())
        : ""
    : "";
  return (
    <span className={cx("lang-pick list-pick", className)}>
      <input
        id={id}
        className="input"
        role="combobox"
        aria-autocomplete="list"
        aria-label={label}
        autoComplete="off"
        spellCheck={false}
        aria-expanded={open && hits.length > 0}
        aria-controls={listId}
        aria-activedescendant={open && hits[active] ? `${listId}-${active}` : undefined}
        value={text ?? chosen?.label ?? ""}
        placeholder={placeholder}
        onFocus={(e) => e.currentTarget.select()}
        onClick={() => {
          if (!open) start("");
        }}
        onChange={(e) => start(e.target.value)}
        onBlur={leave}
        onKeyDown={(e) => {
          const step = { ArrowDown: 1, ArrowUp: -1, PageDown: 10, PageUp: -10 }[e.key];
          if (step) {
            e.preventDefault();
            if (!open) start("");
            else setActive((a) => Math.max(0, Math.min(hits.length - 1, a + step)));
          } else if (e.key === "Enter" && open) {
            e.preventDefault();
            if (hits[active]) choose(hits[active]);
          } else if (e.key === "Escape" && open) {
            e.preventDefault();
            e.stopPropagation(); // closes the list, not the page
            setText(null);
          }
        }}
      />
      <Icon name="down" size={14} />
      <ul
        id={listId}
        role="listbox"
        className="pop lang-list"
        aria-label={label}
        hidden={!open || !hits.length}
      >
        {open &&
          hits.map((o, i) => (
            <li
              key={o.value}
              id={`${listId}-${i}`}
              role="option"
              aria-selected={i === active}
              className={cx(i === active && "is-active", o.value === value && "is-chosen")}
              onPointerDown={(e) => {
                e.preventDefault();
                choose(o);
              }}
              onPointerEnter={() => setActive(i)}
            >
              <span dir="auto">{o.label}</span>
              {o.hint && <span className="lang-tag">{o.hint}</span>}
            </li>
          ))}
      </ul>
      {open && !hits.length && text.trim() && (
        <p className="pop lang-list list-pick-none">{none(text.trim())}</p>
      )}
      <span className="sr-only" aria-live="polite">
        {said}
      </span>
    </span>
  );
}

/** Several languages: each a removable chip, and a picker that adds one. `offer`: languages to
 * add with one click, such as the reader's own. */
export function LangChips({
  value,
  onChange,
  known,
  label,
  offer = [],
}: {
  value: string[];
  onChange: (v: string[]) => void;
  known: string[];
  label: string;
  offer?: string[];
}) {
  const add = (t: string) => {
    if (t && !value.includes(t)) onChange([...value, t]);
  };
  const quick = [...new Set(offer)].filter((t) => t && !value.includes(t));
  // Chosen and offered never look alike: a chosen language is filled and ticked, inside the box,
  // with × to remove it; a suggestion stays outside the box, under "Suggested", outlined, with +.
  return (
    <div className="lang-chips">
      <div className="chips chips-edit">
        {value.map((t) => (
          <span key={t} className="chip chip-chosen" title={t}>
            <Icon name="check" size={12} />
            {langNameEn(t)}
            <button
              type="button"
              className="chip-x"
              aria-label={`Remove ${langNameEn(t)}`}
              onClick={() => onChange(value.filter((x) => x !== t))}
            >
              <Icon name="close" size={12} />
            </button>
          </span>
        ))}
        <LangPicker
          value=""
          onChange={add}
          options={[...quick, ...known].filter((t) => !value.includes(t))}
          label={label}
          placeholder={value.length ? "Add another" : "Add a language"}
          className="chip-input"
        />
      </div>
      {quick.length > 0 && (
        <div className="chip-offers" role="group" aria-label={`Suggested: ${label.toLowerCase()}`}>
          <span className="chip-offers-label">Suggested</span>
          {quick.map((t) => (
            <button
              key={t}
              type="button"
              className="chip chip-offer"
              onClick={() => add(t)}
              aria-label={`Add ${langNameEn(t)}`}
            >
              <Icon name="plus" size={12} />
              {langNameEn(t)}
            </button>
          ))}
        </div>
      )}
    </div>
  );
}

/** A titled region of a settings page: a heading, a short description, its content. No box. */
export function Section({
  title,
  description,
  actions,
  children,
  id,
}: {
  title: ReactNode;
  description?: ReactNode;
  actions?: ReactNode;
  children?: ReactNode;
  id?: string;
}) {
  return (
    <section className="section" aria-labelledby={id}>
      <header className="section-head">
        <div>
          <h3 id={id}>{title}</h3>
          {description && <p className="section-desc">{description}</p>}
        </div>
        {actions && <div className="section-actions">{actions}</div>}
      </header>
      {children}
    </section>
  );
}

type FoldBody = ReactNode | ((open: boolean) => ReactNode); // a function renders what polls only while open

/** A disclosure whose open state this browser remembers, per `id`. */
/** Opens fold `id` where it is next shown, as the person's own opening of it is remembered: for a
 * link that leads to what it holds. */
export function openFold(id: string) {
  try {
    localStorage.setItem(`wavescribe.fold.${id}`, "1");
  } catch {
    /* it opens closed then */
  }
}

export function Fold({
  id,
  summary,
  children,
  open: initial = false,
  className,
}: {
  id: string;
  summary: ReactNode;
  children: FoldBody;
  open?: boolean;
  className?: string;
}) {
  const key = `wavescribe.fold.${id}`;
  const [open, setOpen] = useState(() => {
    try {
      const v = localStorage.getItem(key);
      return v === null ? initial : v === "1";
    } catch {
      return initial;
    }
  });
  return (
    <details
      className={cx("fold", className)}
      open={open}
      onToggle={(e) => {
        const now = e.currentTarget.open;
        setOpen(now);
        try {
          localStorage.setItem(key, now ? "1" : "0");
        } catch {
          /* remembered for this visit only */
        }
      }}
    >
      <summary>
        <Icon name="right" size={14} className="fold-chev" />
        {summary}
      </summary>
      <div className="fold-body">{typeof children === "function" ? children(open) : children}</div>
    </details>
  );
}

/** A section's rarely needed controls, folded away until asked for. Closed at first; each section
 * remembers whether it was left open. `label` may carry words only a screen reader hears, where
 * several of them sit on one page ("Advanced settings of Receiver B"). */
export const Advanced = ({
  id,
  children,
  label = "Advanced",
}: {
  id: string;
  children: FoldBody;
  label?: ReactNode;
}) => (
  <Fold id={`adv.${id}`} summary={label} className="adv">
    {children}
  </Fold>
);

export interface Col {
  label: ReactNode;
  num?: boolean;
  width?: string;
}
/** `caption` names the table for screen readers; `labelledBy` names it by a heading already on
 * the page instead, so the name isn't said twice. */
export function Table({
  cols,
  children,
  empty = "Nothing yet",
  caption,
  labelledBy,
}: {
  cols: Col[];
  children: ReactNode;
  empty?: ReactNode;
  caption?: string;
  labelledBy?: string;
}) {
  const rows = Array.isArray(children)
    ? children.flat().filter(Boolean)
    : children
      ? [children]
      : [];
  return (
    <div className="table-wrap">
      <table className="table" aria-labelledby={labelledBy}>
        {caption && <caption className="sr-only">{caption}</caption>}
        <thead>
          <tr>
            {cols.map((c, i) => (
              <th
                key={i}
                className={c.num ? "num" : undefined}
                style={c.width ? { width: c.width } : undefined}
              >
                {c.label}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.length ? (
            children
          ) : (
            <tr>
              <td colSpan={cols.length} className="table-empty">
                {empty}
              </td>
            </tr>
          )}
        </tbody>
      </table>
    </div>
  );
}

/** A button that asks once more before doing something hard to undo. */
/** A destructive action asked twice. The question stays until it is answered or focus moves
 * elsewhere, so reading it never runs out of time. */
export function ConfirmButton({
  children,
  confirm,
  onConfirm,
  icon,
  size = "md",
  variant = "ghost",
}: {
  children: ReactNode;
  confirm: string;
  onConfirm: () => Promise<unknown> | void;
  icon?: IconName;
  size?: "sm" | "md";
  variant?: Variant;
}) {
  const [armed, setArmed] = useState(false);
  const [busy, setBusy] = useState(false);
  const ref = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    if (armed) ref.current?.focus();
  }, [armed]);
  if (!armed)
    return (
      <Button variant={variant} size={size} icon={icon} onClick={() => setArmed(true)}>
        {children}
      </Button>
    );
  return (
    <span
      className="confirm"
      onBlur={(e) => {
        if (!busy && !e.currentTarget.contains(e.relatedTarget as Node)) setArmed(false);
      }}
      onKeyDown={(e) => {
        if (e.key === "Escape") setArmed(false);
      }}
    >
      <Button
        ref={ref}
        variant="danger"
        size={size}
        busy={busy}
        onClick={async () => {
          setBusy(true);
          try {
            await onConfirm();
          } finally {
            setBusy(false);
            setArmed(false);
          }
        }}
      >
        {confirm}
      </Button>
      <Button variant="ghost" size={size} onClick={() => setArmed(false)}>
        Cancel
      </Button>
    </span>
  );
}

// -- toasts ----------------------------------------------------------------------------------
interface ToastItem {
  id: number;
  text: string;
  bad: boolean;
}
const toasts: ToastItem[] = [];
let toastId = 0;
export function toast(text: string, bad = false) {
  const t = { id: ++toastId, text, bad };
  toasts.push(t);
  emit("toast");
  setTimeout(
    () => {
      toasts.splice(toasts.indexOf(t), 1);
      emit("toast");
    },
    bad ? 7000 : 3200,
  );
}
export function Toasts() {
  useTopics("toast");
  return (
    <div className="toasts" role="status" aria-live="polite">
      {toasts.map((t) => (
        <div key={t.id} className={cx("toast", t.bad && "toast-bad")}>
          {t.bad && <Icon name="warn" />}
          {t.text}
        </div>
      ))}
    </div>
  );
}

/** Runs an action, reports failure as a toast and success when `done` is given. */
export async function act<T>(fn: () => Promise<T>, done?: string): Promise<T | undefined> {
  try {
    const r = await fn();
    if (done) toast(done);
    return r;
  } catch (e) {
    // Refused for the terms: their panel asks (terms/TermsAsk.tsx), and nothing else says it.
    if (!waitsForTerms(e)) toast((e as Error).message, true);
    return undefined;
  }
}

/** A button whose click runs `act`, disabled while it runs. */
export function ActButton({
  run,
  done,
  ...rest
}: ButtonProps & { run: () => Promise<unknown>; done?: string }) {
  const [busy, setBusy] = useState(false);
  const self = useRef<HTMLButtonElement>(null);
  const press = async () => {
    // Disabled while it runs, it drops the focus: it takes it back after, where it is still on the
    // page and nothing else took it meanwhile.
    const had = document.activeElement === self.current;
    setBusy(true);
    try {
      await act(run, done);
    } finally {
      setBusy(false);
      if (had)
        requestAnimationFrame(() => {
          if (self.current?.isConnected && document.activeElement === document.body)
            self.current.focus();
        });
    }
  };
  return <Button {...rest} ref={self} busy={busy} onClick={press} />;
}

/** Closes a popover on Escape or a click outside it, and returns focus to its button. */
export function useDismiss(
  open: boolean,
  close: () => void,
  refs: React.RefObject<HTMLElement | null>[],
) {
  useEffect(() => {
    if (!open) return;
    const onDown = (e: PointerEvent) => {
      if (!refs.some((r) => r.current?.contains(e.target as Node))) close();
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        e.stopPropagation();
        close();
        (refs[0].current as HTMLElement | null)?.focus();
      }
    };
    document.addEventListener("pointerdown", onDown);
    document.addEventListener("keydown", onKey, true);
    return () => {
      document.removeEventListener("pointerdown", onDown);
      document.removeEventListener("keydown", onKey, true);
    };
  }, [open]);
}
