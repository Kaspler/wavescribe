// The browser tab's title while a screen is open: what it shows, most particular first, then the
// program's name; just the name again once the screen closes.
import { useEffect } from "react";

const NAME = "Wavescribe";

/** Titles the tab "Paste a link · Internet · Wavescribe" from ("Paste a link", "Internet"). */
export function useDocumentTitle(...parts: string[]) {
  const title = [...parts, NAME].join(" · ");
  useEffect(() => {
    document.title = title;
    return () => {
      document.title = NAME;
    };
  }, [title]);
}
