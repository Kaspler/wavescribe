// The journey as the server keeps it (GET /api/manage/setup), loaded once for the app shell, which
// opens the journey first while it isn't finished and this home isn't in use yet.
import { v1 } from "../lib/http";
import { emit } from "../lib/store";
import type { Journey } from "./words";

export const JS: { view: Journey | null; loaded: boolean; left: boolean } = {
  view: null,
  loaded: false,
  left: false,
};

export async function loadJourney(): Promise<Journey | null> {
  try {
    JS.view = (await v1("GET", "/api/v1/setup")) as unknown as Journey;
  } catch {
    JS.view = null; // another device: no journey here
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
