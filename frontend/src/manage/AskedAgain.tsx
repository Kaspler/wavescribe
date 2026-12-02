// One line where the page asks something again because the file that held the answer couldn't be
// read at start (damaged_files' `asks_again`, in every hub status): the terms, the first start, a
// confirmation's tick, a licence's accept. Said from the same field as Health's section, and
// leads there. Nothing shows when no file asks it again.
import { S } from "../lib/live";
import { useTopics } from "../lib/store";
import { type Again, askedAgain } from "./damaged";

/** `before`: for something that may have been given before ("If you confirmed this before: …"). */
export function AskedAgain({
  what,
  before,
  className = "m-hint",
}: {
  what: Again;
  before?: string;
  className?: string;
}) {
  useTopics("status");
  const why = askedAgain(S.status?.damaged_files, what);
  if (!why) return null;
  const said = before ? `${before}: ${why}.` : `${why.charAt(0).toUpperCase()}${why.slice(1)}.`;
  return (
    <p className={className} role="note">
      {said} <a href="#/settings/health">Details in Health</a>.
    </p>
  );
}
