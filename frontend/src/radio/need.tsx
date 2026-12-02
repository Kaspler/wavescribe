// What a Radio button still needs before it can do what it says (lib/needs.ts, the designer's
// pattern): the button is never greyed out for it. Pressed, it moves to what is missing and says
// there what it needs, read out; where nothing on the page answers it (no receiver is free), it
// says why beside the button. The person's own tick stays theirs: pressing only points at it.
import { NeedTick, type Told } from "../components/ui";
import { docUrl } from "../manage/api";
import { settingParts, WHATS_KEPT } from "./offers";
import { CONFIRM_SAY, noFreeWords } from "./words";

export { noFreeWords };

/** Where a confirmation given can be taken back: Settings, Storage and privacy (What's kept of each
 * kind of radio). */
export const TAKE_BACK_HASH = "#/settings/storage";

/** The person's confirmation for a kind of radio, where an act on it waits for one that isn't given
 * yet: the server's own sentence for it (`says`, from the radio view's confirmations: words.ts
 * policiesOf), never the page's, and never ticked for them; beside it the kind's warning, as the
 * server words it (`warning`), and where it can be taken back. With `told`, a button waits for it;
 * without, ticking it confirms at once. */
export function ListenTick({
  id,
  says,
  warning,
  checked,
  onChange,
  told,
  disabled,
}: {
  id: string;
  says: string;
  warning?: string | null;
  checked: boolean;
  onChange: (v: boolean) => void;
  told?: Told;
  disabled?: boolean;
}) {
  return (
    <NeedTick
      id={id}
      checked={checked}
      onChange={onChange}
      told={told}
      say={CONFIRM_SAY}
      disabled={disabled}
    >
      {says}{" "}
      <span className="rd-hint">
        {warning && <>{warning} </>}
        Check{" "}
        <a
          className="rd-link"
          href={docUrl("RADIO.md#the-law-where-you-are")}
          target="_blank"
          rel="noreferrer"
        >
          The law where you are
        </a>{" "}
        for this kind of radio; you can take it back in{" "}
        <a className="rd-link" href={TAKE_BACK_HASH}>
          Settings
        </a>
        .
      </span>
    </NeedTick>
  );
}

/** One of the person's own settings that closes an act now (offers.ts settingOf): the server's
 * sentence as plain text, its "What's kept" the way to where that is set. Never a tick, never a
 * fact: nothing here asks for more to be kept. */
export function SettingSays({ says }: { says: string }) {
  const parts = settingParts(says);
  const link = (
    <a className="rd-link" href={TAKE_BACK_HASH}>
      {WHATS_KEPT}
    </a>
  );
  return parts ? (
    <>
      {parts[0]}
      {link}
      {parts[1]}
    </>
  ) : (
    <>
      {says} ({link})
    </>
  );
}
