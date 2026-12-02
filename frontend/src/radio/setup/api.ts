// The one door between the antenna pages and Wavescribe: the catalogue of kinds, fetched once per
// version, and the antenna and link writes. Wavescribe keeps the antennas and works out what each
// should hear; the page sends what the person says and draws what comes back.
import { useEffect, useState } from "react";
import { del, get, post } from "../../manage/api";
import { type Antenna, type Catalogue, type Draft, type Setup, setupFrom } from "./model";

let catalogue: Catalogue | null = null;
let loading: Promise<Catalogue | null> | null = null;

/** The catalogue for `version` (GET /radio's `antenna_catalogue`): fetched once, again only when the
 * version changes (another region, another Wavescribe). */
export function useCatalogue(version: string | null | undefined): Catalogue | null {
  const fits = (c: Catalogue | null) => !!c && (!version || c.version === version);
  const [c, setC] = useState<Catalogue | null>(fits(catalogue) ? catalogue : null);
  useEffect(() => {
    if (fits(catalogue)) {
      setC(catalogue);
      return;
    }
    let live = true;
    if (!loading) {
      loading = get<Catalogue>("/radio/antenna_kinds")
        .then((x) => (catalogue = x))
        .catch(() => null)
        .finally(() => {
          loading = null;
        });
    }
    loading.then((x) => {
      if (live) setC(x);
    });
    return () => {
      live = false;
    };
  }, [version]);
  return c;
}

/** Everything the antenna pages show, from what GET /radio says now and the catalogue. */
export const setupOf = (
  radio: Parameters<typeof setupFrom>[0],
  cat: Catalogue | null = null,
): Setup => setupFrom(radio, cat);

/** A draft as the server takes it: what isn't said is left out, a length taken back is null. */
const bodyOf = (d: Draft, editing: boolean) => ({
  name: d.name,
  kind: d.kind,
  chargers_near: d.chargers_near,
  ...(d.size_cm != null ? { size_cm: d.size_cm } : editing ? { size_cm: null } : {}),
  ...(d.place ? { place: d.place } : {}),
  ...(d.filtered != null ? { filtered: d.filtered } : {}),
  ...(d.range_mhz ? { range_mhz: d.range_mhz } : {}),
  ...(d.coated_glass != null ? { coated_glass: d.coated_glass } : {}),
});

/** Saves a new antenna (or changes `id`) and gives it to `rx` when one is named. */
export async function saveAntenna(
  d: Draft,
  opts: { id?: string; rx?: string } = {},
): Promise<string> {
  const { antenna } = opts.id
    ? await post<{ antenna: Antenna }>(
        `/radio/antennas/${encodeURIComponent(opts.id)}`,
        bodyOf(d, true),
      )
    : await post<{ antenna: Antenna }>("/radio/antennas", bodyOf(d, false));
  if (opts.rx) await post(`/receivers/${encodeURIComponent(opts.rx)}`, { antenna: antenna.id });
  return antenna.id;
}

/** Gives receiver `rx` the antenna `id`, or none. Never retunes or restarts anything. */
export async function linkAntenna(rx: string, id: string | null): Promise<void> {
  await post(`/receivers/${encodeURIComponent(rx)}`, { antenna: id });
}

/** Forgets an antenna; the receivers that had it have none. */
export async function forgetAntenna(id: string): Promise<string[]> {
  return (
    (await del<{ unlinked: string[] }>(`/radio/antennas/${encodeURIComponent(id)}`)).unlinked || []
  );
}
