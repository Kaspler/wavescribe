// A receiver set up here that isn't plugged in: My setup says so under its name, with Remove in
// sight and, before it is pressed, what Remove does to its stations (they go with it; what they
// wrote down stays). Radio's lane for such a receiver leads here (at.ts), the one place to remove it.
import { ConfirmButton, act } from "../../components/ui";
import { type Any, v1 } from "../../lib/http";
import { goneWords, rxName } from "./receivers";

export function GoneReceiver({ d, reload }: { d: Any; reload: () => Promise<void> }) {
  // its own stations, wherever they run or wait now: the receiver can't go while one is left
  const stations: Any[] = d.assigned || [];
  const inFile = stations.filter((s) => s.origin === "file").map((s) => s.name || s.id);
  const w = goneWords(
    rxName(d.id),
    stations.map((s) => s.name || s.id),
    d.origin !== "page",
    inFile,
  );
  return (
    <div className="su-gone" role="status">
      <p>{w.line}</p>
      {w.confirm && (
        <div className="su-gone-act">
          <ConfirmButton
            icon="trash"
            confirm={w.confirm}
            onConfirm={() =>
              act(async () => {
                for (const s of stations)
                  await v1("DELETE", "/api/v1/stations/{id}", { params: { id: s.id } });
                await v1("DELETE", "/api/v1/receivers/{id}", { params: { id: d.id } });
                await reload();
              }, "Removed")
            }
          >
            Remove Receiver {rxName(d.id)}
          </ConfirmButton>
          {w.after && <p className="m-hint">{w.after}</p>}
        </div>
      )}
    </div>
  );
}
