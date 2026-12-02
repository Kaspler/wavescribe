// What a line of transcript's menu does (reading/Column.tsx): Play from here, Copy the line, Copy
// the translation where the column shows one, Copy with time and station. Plain, so it can be
// tested without a page.

type Utt = { key: string; id: number | null; audio: boolean };

/** The lines that play from `key` to the end of its paragraph: those with their sound kept. */
export function fromHere(utts: Utt[], key: string): number[] {
  const i = utts.findIndex((u) => u.key === key);
  return i < 0
    ? []
    : utts
        .slice(i)
        .filter((u) => u.audio && u.id != null)
        .map((u) => u.id!);
}

/** The words copied: the line as heard; its translation, where one is shown; and, for pasting
 * elsewhere, the station and the time on a line of their own above both. */
export function lineCopy(o: {
  heard: string;
  translation: string | null;
  station: string;
  when: string;
}) {
  const heard = plain(o.heard);
  const translation = o.translation && o.translation !== o.heard ? plain(o.translation) : null;
  return {
    line: heard,
    translation,
    withTime: [`${o.station}, ${o.when}`, heard, ...(translation ? [translation] : [])].join("\n"),
  };
}

/** A word the model couldn't make out is "…", as the column shows it. */
const plain = (t: string) => t.replace(/<unk>/gi, "…");
