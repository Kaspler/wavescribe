// The small mark after a radio of your own's name in Read's station list (lib/inputs.ts): a cable
// or a microphone, with its text name for assistive technology; nothing for any other station.
import { Icon } from "../components/Icon";
import { inputMark } from "../lib/inputs";
import type { Station } from "../lib/types";

export function InputMark({ st }: { st: Station }) {
  const mark = inputMark(st);
  if (!mark) return null;
  return (
    <span className="in-mark" title={mark.name}>
      <Icon name={mark.icon} size={12} aria-hidden="true" />
      <span className="sr-only">, {mark.name}</span>
    </span>
  );
}
