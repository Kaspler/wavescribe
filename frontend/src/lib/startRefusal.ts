// What the page offers beside a refused Start (app.py, start_station): its sentence is shown as
// the server wrote it, and its code says whether there is something to press. A plain function,
// so it can be tested without a page.

/** Whether "Switch it on" is offered beside a refused Start: the station is switched off on the
 * page (code switched_off). Not for anything else, "unconfirmed" included: a region's
 * confirmation is given in Settings, so that sentence is only said. */
export function switchesOn(data: unknown): boolean {
  const code = data && typeof data === "object" ? (data as { code?: unknown }).code : null;
  return code === "switched_off";
}
