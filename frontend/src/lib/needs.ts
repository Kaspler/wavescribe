// What a form still needs before its main button can do what it says: each question left
// unanswered, in the order the form asks them, with the words that say what it needs. The button
// is never disabled for these. Each such question is marked from the start, and pressing the
// button moves to the first one and says there what it needs (components/ui.tsx, Field).
export interface Need {
  /** Where it is asked: the `data-need` of the question's box. */
  id: string;
  say: string;
}

/** The need asked at `id`, if it is still unanswered. */
export const needAt = (needs: readonly Need[], id: string): Need | undefined =>
  needs.find((n) => n.id === id);
