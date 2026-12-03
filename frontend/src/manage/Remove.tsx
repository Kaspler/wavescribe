// "Remove Wavescribe", under Storage and privacy: what it keeps on this Mac and where, sized where
// the server counts it, and the guide's steps for taking it all away. The page deletes nothing
// here: a model goes from its row under Languages, everything else by the person, in the Finder.
import type { ModelsView } from "../lib/models";
import { sizeText } from "../lib/words";
import { LinkButton, Section } from "../components/ui";
import { type Any, v1 } from "../lib/http";
import { usePoll } from "../lib/poll";
import { docUrl } from "./api";
import { keptPlaces } from "./removal";

export function RemoveWavescribe() {
  const { data } = usePoll(async () => {
    const [node, status, models] = await Promise.all([
      v1("GET", "/api/v1/node"),
      v1("GET", "/api/v1/health"),
      v1("GET", "/api/v1/models").catch(() => null),
    ]);
    return { node: node as Any, status: status as Any, models: models as ModelsView | null };
  }, null);
  if (!data) return null;
  const macApp = !!data.node.mac_app;
  const st = data.status.store;
  const heardBytes = st ? (st.db_bytes || 0) + (st.audio_bytes || 0) : undefined;
  const installed = (data.models?.models || []).filter((e) => e.installed);
  const modelBytes = installed.length
    ? installed.reduce((s, e) => s + (e.size_gb || 0) * 1e9, 0)
    : undefined;
  const places = keptPlaces({ macApp, heardBytes, modelBytes });
  return (
    <Section
      id="st-remove"
      title="Remove Wavescribe"
      description={
        macApp
          ? "Everything it keeps is on this Mac, in the places below; nothing is sent anywhere. To take it all away, quit Wavescribe (⌘Q), then move these to the Trash: in the Finder, Go → Go to Folder… (⇧⌘G) opens each one."
          : "Everything it keeps is on this machine, in the places below; nothing is sent anywhere. Most of it is inside the Wavescribe folder; the guide's first two steps, run in that folder, stop the background service and remove the models before the folder goes."
      }
    >
      <ul className="rm-list">
        {places.map((p) => (
          <li key={p.what}>
            <span className="rm-what">
              {p.what}
              {p.shared ? (
                <span className="m-hint">
                  {" "}
                  · shared with other programs: only what Wavescribe downloaded goes
                </span>
              ) : null}
            </span>
            <span className="rm-where">
              {p.where.map((w) => (
                <code key={w} className="rm-path">
                  {w}
                </code>
              ))}
              {p.inside && <span className="m-hint">{p.inside}</span>}
            </span>
            {p.bytes ? <span className="rm-size num">{sizeText(p.bytes)}</span> : null}
          </li>
        ))}
      </ul>
      <p className="m-hint rm-keep">
        Keep the settings and what was heard somewhere else if you may come back. To free room and
        keep Wavescribe, remove a model under Languages instead.
      </p>
      <div className="m-actions">
        <LinkButton
          href={
            macApp
              ? docUrl("MAC_APP.md#removing-wavescribe")
              : docUrl("GETTING_STARTED.md#removing-wavescribe")
          }
          variant="primary"
        >
          How to remove it, step by step
        </LinkButton>
        <LinkButton href="#/settings/languages" variant="ghost">
          Remove a model
        </LinkButton>
      </div>
    </Section>
  );
}
