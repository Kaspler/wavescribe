// The journey as the server keeps it (GET /api/manage/setup), loaded once for the app shell, which
// opens the journey first while it isn't finished and this home isn't in use yet.
import { emit } from "../lib/store";
import type { Journey } from "./words";

export const JS: { view: Journey | null; loaded: boolean; left: boolean } = {
  view: null,
  loaded: false,
  left: false,
};

export async function loadJourney(): Promise<Journey | null> {
  try {
    const r = await fetch("/api/manage/setup", { headers: { "X-Wavescribe": "1" } });
    // An older server, or another device: no journey here.
    JS.view = r.ok ? ((await r.json()) as Journey) : null;
  } catch {
    JS.view = null;
  }
  JS.loaded = true;
  emit("journey");
  return JS.view;
}

/** Left (finished or skipped) in this window: the app opens, whatever the server said before. */
export function leaveJourney(view?: Journey | null) {
  if (view) JS.view = view;
  JS.left = true;
  emit("journey");
}
