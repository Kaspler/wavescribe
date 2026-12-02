// Settings → Storage and privacy: what Wavescribe remembers of the radio heard here (each
// frequency a scan or a receiver heard, with its name), and Forget all. Kept stations, what they
// wrote down, what was caught on the air and each receiver's own signals stay.
import { ConfirmButton, Section, act } from "../components/ui";
import { type Any, del, get } from "../lib/http";
import { usePoll } from "../lib/poll";

export function ForgetHeard() {
  // A Wavescribe without radio answers nothing here, and the section isn't shown.
  const { data, reload } = usePoll(
    () => get("/radio").catch(() => null) as Promise<Any | null>,
    null,
  );
  if (!data) return null;
  const n: number = data.heard?.length ?? 0;
  return (
    <Section
      id="forget-heard"
      title="Heard on the air"
      description="Wavescribe remembers each frequency heard here, with its name (from the station itself, or the one you gave it), so Radio can show it again. Forget all clears that list. Your stations, everything they wrote down, what was caught on the air and each receiver's own signals stay."
      actions={
        n > 0 && (
          <ConfirmButton
            icon="trash"
            size="sm"
            confirm="Forget everything heard"
            onConfirm={() =>
              act(async () => {
                await del("/radio/heard");
                await reload();
              }, "Forgotten")
            }
          >
            Forget all
          </ConfirmButton>
        )
      }
    >
      <p className="m-line">
        {n === 0
          ? "Nothing heard on the air is remembered."
          : n === 1
            ? "One frequency is remembered."
            : `${n} frequencies are remembered.`}
      </p>
    </Section>
  );
}
