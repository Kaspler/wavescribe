// Save: a place kept in Found to look at later, with a name if you like ("saved by you" there).
// Nothing listens to it. In the listening bar and in a find's panel; shown only where the server
// keeps Found (asked once a visit).
import { useEffect, useState } from "react";
import { Button, toast } from "../components/ui";
import { foundCalls } from "./found";
import { fmtMhz } from "./words";

let can: Promise<boolean> | null = null;
/** Whether this Wavescribe keeps Found: asked once a visit. */
export const foundKept = () =>
  (can ??= foundCalls.list(null).then(
    (l) => !!l,
    () => false,
  ));

export function SaveHere({
  mhz,
  name = null,
  size = "sm",
  onSaved,
}: {
  mhz: number;
  name?: string | null;
  size?: "sm" | "md";
  onSaved?: () => void;
}) {
  const [shown, setShown] = useState(false);
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [draft, setDraft] = useState("");
  useEffect(() => {
    let on = true;
    void foundKept().then((k) => on && setShown(k));
    return () => {
      on = false;
    };
  }, []);
  if (!shown) return null;
  const f = fmtMhz(mhz, null);
  const save = async () => {
    setBusy(true);
    try {
      const r = await foundCalls.save(mhz, draft || name);
      toast(`Saved: ${r?.saved?.name ?? (draft.trim() || name || `${f} MHz`)} · in Found`);
      setOpen(false);
      setDraft("");
      onSaved?.();
    } catch (e) {
      toast((e as Error).message, true);
    } finally {
      setBusy(false);
    }
  };
  if (!open) {
    return (
      <Button
        size={size}
        variant="secondary"
        icon="pin"
        onClick={() => setOpen(true)}
        title={`Save ${f} MHz in Found to look at later; nothing listens to it`}
      >
        Save
      </Button>
    );
  }
  return (
    <form
      className="rd-save"
      onSubmit={(e) => {
        e.preventDefault();
        void save();
      }}
    >
      <input
        className="input rd-save-in"
        value={draft}
        autoFocus
        placeholder={name ?? "Name, if you like"}
        aria-label={`Name for ${f} MHz, if you like`}
        onChange={(e) => setDraft(e.target.value)}
        onKeyDown={(e) => {
          if (e.key === "Escape") {
            e.preventDefault();
            e.stopPropagation();
            setOpen(false);
          }
        }}
      />
      <Button size={size} type="submit" busy={busy}>
        Save
      </Button>
      <Button size={size} variant="ghost" type="button" onClick={() => setOpen(false)}>
        Cancel
      </Button>
    </form>
  );
}
