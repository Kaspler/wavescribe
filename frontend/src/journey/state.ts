// The journey as the server keeps it (GET /api/v1/setup), loaded once for the app shell, which
// opens the journey first while it isn't finished and this home isn't in use yet.
import type { SetSetupJob } from "../lib/api-types";
import { keepVideos } from "../lib/guideVideos";
import { v1 } from "../lib/http";
import { waitsForTerms } from "../lib/waitsForTerms";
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

/** Switches each of `jobs` off at the server (`declined`), or back on, one after another; the
 * server lets only the jobs it lists as declinable be switched. */
export async function declineJobs(jobs: { id: string }[], declined: boolean) {
  for (const j of jobs)
    await v1("POST", "/api/v1/setup/jobs/{job}", {
      params: { job: j.id as SetSetupJob["params"]["job"] }, // allowed: declinable ones only
      body: { declined },
    });
}

/** The first start's Download: the models (`ids`, through `models`), then the screens' videos
 * when ticked, on their own download. The videos' refusal (no room, say) is returned to be said,
 * and the first start carries on without them; refused for the terms, it is thrown, so the step
 * stays: the panel asks, and the person presses again themselves. */
export async function downloadAll(
  ids: string[],
  videos: boolean,
  models: (ids: string[]) => Promise<void>,
): Promise<string | null> {
  if (ids.length) await models(ids);
  if (!videos) return null;
  try {
    keepVideos(await v1("POST", "/api/v1/guides/videos/download"));
    return null;
  } catch (e) {
    if (waitsForTerms(e)) throw e;
    return e instanceof Error ? e.message : String(e);
  }
}

/** Left (finished or skipped) in this window: the app opens, whatever the server said before. */
export function leaveJourney(view?: Journey | null) {
  if (view) JS.view = view;
  JS.left = true;
  emit("journey");
}
