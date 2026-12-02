// Muting a rule for a while, from its row in Settings → Alerts and from an alert's card: the page's
// menu (lib/menu.tsx) with the three ways, each saying when it would end, under one line on what
// muting does. Once muted, the place it was opened from shows the mute and "Switch it back on"
// (MutedLine) instead of its opener, and the focus goes there.
import { useEffect, useState } from "react";
import { Menu, type MenuApi, MenuItem } from "../lib/menu";
import { MUTE_CHOICES, MUTE_SAYS, type MuteChoice, choiceLine, mutedWords } from "../lib/mutes";
import { hm } from "../lib/time";
import { type Any } from "../manage/api";
import { muteRule } from "../reading/ruleMutes";
import { Button, NeedLine, toast } from "./ui";

/** The menu, while open for a rule (`menu.of` is its id). `name`: the rule as people read it.
 * `then`: the rules view the change answered with, and the id of what takes the focus. */
export function MuteMenu({
  menu,
  name,
  then,
}: {
  menu: MenuApi;
  name: string;
  then?: (view: Any, id: string) => string | null;
}) {
  const [busy, setBusy] = useState<MuteChoice | null>(null);
  const [why, setWhy] = useState<string | null>(null);
  useEffect(() => setWhy(null), [menu.of]);
  const id = menu.of;
  if (id == null) return null;
  const now = Date.now() / 1000;
  const note = `${menu.id}-says`;
  const press = async (choice: MuteChoice) => {
    setBusy(choice);
    setWhy(null);
    try {
      const view = await muteRule(id, choice);
      const r = (view?.rules || []).find((x: Any) => x.id === id);
      const focus = then?.(view, id) ?? null;
      menu.close(false);
      toast(r ? mutedWords(r.muted_until, hm) : "Muted");
      if (focus) requestAnimationFrame(() => document.getElementById(focus)?.focus());
    } catch (e) {
      setWhy(e instanceof Error ? e.message : String(e)); // the menu stays open, with the server's words
    } finally {
      setBusy(null);
    }
  };
  return (
    <Menu menu={menu} label={`Mute ${name}`} className="mute-menu">
      <p className="menu-pop-note" id={note}>
        {MUTE_SAYS}
      </p>
      {MUTE_CHOICES.map((c) => {
        const line = choiceLine(c.value, now, hm);
        return (
          <MenuItem
            key={c.value}
            onSelect={() => {
              if (!busy) void press(c.value);
            }}
            aria-busy={busy === c.value || undefined}
            aria-describedby={note}
          >
            <span className="menu-pop-title">{c.title}</span>
            {line && <span className="menu-pop-sub num">{line}</span>}
          </MenuItem>
        );
      })}
      {why && <NeedLine need={{ id: `${menu.id}-why`, say: why }} told />}
    </Menu>
  );
}

/** Where a muted rule is shown: its mute in words and the way to switch it back on. `unmuteId`
 * names the button, so the focus can be brought to it once muted; `then` as for MuteMenu. */
export function MutedLine({
  rule,
  until,
  unmuteId,
  className,
  then,
  children,
}: {
  rule: string;
  until: number | null | undefined;
  unmuteId: string;
  className?: string;
  then?: (view: Any, id: string) => string | null;
  children?: React.ReactNode;
}) {
  const [busy, setBusy] = useState(false);
  const back = async () => {
    setBusy(true);
    try {
      const view = await muteRule(rule, null);
      const focus = then?.(view, rule) ?? null;
      toast("Switched back on");
      if (focus) requestAnimationFrame(() => document.getElementById(focus)?.focus());
    } catch (e) {
      toast(e instanceof Error ? e.message : String(e), true);
    } finally {
      setBusy(false);
    }
  };
  return (
    <div className={className ? `muted-line ${className}` : "muted-line"}>
      <span>
        <strong>{mutedWords(until, hm)}.</strong> {children}
      </span>
      <Button id={unmuteId} size="sm" variant="secondary" busy={busy} onClick={back}>
        Switch it back on
      </Button>
    </div>
  );
}
