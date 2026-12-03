// For other programs, under Connections: this node's name and address, its feed tokens, and how
// other programs read it.
import { useState } from "react";
import { day } from "../lib/time";
import {
  ActButton,
  Button,
  ChoiceChips,
  ConfirmButton,
  Field,
  Input,
  LinkButton,
  Section,
  Table,
  act,
  toast,
} from "../components/ui";
import type { ListTokens } from "../lib/api-types";
import { type Any, ApiError, type V1Answer, v1 } from "../lib/http";
import { NODE_NAME_MAX, TOKEN_LABEL_MAX, publicUrlLong } from "../lib/limits";
import { usePoll } from "../lib/poll";
import { docUrl } from "./api";

type Token = V1Answer<ListTokens>["tokens"][number];

export function FeedApi() {
  const {
    data: v,
    error,
    reload,
  } = usePoll(async () => {
    const [node, { tokens }] = await Promise.all([
      v1("GET", "/api/v1/node"),
      v1("GET", "/api/v1/tokens"),
    ]);
    return { node: node as Any, tokens };
  }, null);
  if (!v) return <p className="m-loading">{error ? `Couldn't load: ${error}` : "Loading…"}</p>;
  return (
    <>
      <Node node={v.node} />
      <Tokens tokens={v.tokens} reload={reload} />
      <Feed base={v.node.url || location.origin} />
      <Central />
    </>
  );
}

function Node({ node }: { node: Any }) {
  const [name, setName] = useState(node.settings.name || "");
  const [pub, setPub] = useState(node.settings.public_url || "");
  return (
    <Section
      id="api-node"
      title="This node"
      description={
        node.lan
          ? `Listening on the network (${node.mac_app ? "Let Devices on This Wi-Fi Read Along is on in the app's menu" : "--lan"}), port ${node.port}. ${node.tokens_required ? "Other machines need a feed token." : "No feed tokens yet, so anyone on the network can read the feed, as they can read the page."}`
          : node.mac_app
            ? `Only this Mac can connect; Let Devices on This Wi-Fi Read Along, in the app's menu, lets other machines read the feed. Port ${node.port}.`
            : `Only this machine can connect; start with --lan to let other machines read the feed. Port ${node.port}.`
      }
    >
      <div className="m-form">
        <Field
          id="n-name"
          label="Name"
          hint="Shown on a central server and in every event. “wavescribe” until you name it."
        >
          <Input
            id="n-name"
            value={name}
            maxLength={NODE_NAME_MAX}
            placeholder={node.name}
            onChange={(e) => setName(e.target.value)}
          />
        </Field>
        <Field
          id="n-url"
          label="Public URL"
          hint="The address other machines use for this one, such as a proxy's public name; audio and CAP links in events point here. Empty: this machine's address on the network."
        >
          <Input
            id="n-url"
            type="url"
            value={pub}
            placeholder={node.url || location.origin}
            className="mono"
            onChange={(e) => setPub(e.target.value)}
          />
        </Field>
      </div>
      <div className="m-actions">
        <ActButton
          variant="primary"
          done="Saved"
          run={async () => {
            const long = publicUrlLong(pub);
            if (long) throw new Error(long);
            return v1("POST", "/api/v1/node", { body: { name, public_url: pub } });
          }}
        >
          Save
        </ActButton>
      </div>
    </Section>
  );
}

function Tokens({ tokens, reload }: { tokens: Token[]; reload: () => Promise<void> }) {
  const [label, setLabel] = useState("");
  const [scopes, setScopes] = useState<string[]>(["read"]);
  const [made, setMade] = useState<{ token: string; note?: string } | null>(null);
  return (
    <Section
      id="api-tokens"
      title="Access codes (feed tokens)"
      description="Once the first token exists, other machines need one, sent as Authorization: Bearer <token>. A browser's EventSource, which can't send it, gets a one-time ticket from POST /feed/v1/ticket and uses ?ticket=. Only a hash is kept, so a token is shown once."
    >
      <Table
        caption="Access codes"
        empty="No access codes yet."
        cols={[
          { label: "Label" },
          { label: "Scopes" },
          { label: "Made" },
          { label: "", width: "1%" },
        ]}
      >
        {tokens.map((t) => (
          <tr key={t.id}>
            <td>{t.label || "–"}</td>
            <td>{t.scopes.join(", ")}</td>
            <td>{day(t.created)}</td>
            <td>
              <ConfirmButton
                size="sm"
                confirm="Revoke it"
                onConfirm={() =>
                  act(async () => {
                    // The page revokes any token. One revoked already (in another window, or
                    // with a command) is gone either way.
                    await v1("DELETE", "/api/v1/tokens/{id}", { params: { id: t.id } }).catch(
                      (e) => {
                        if (!(e instanceof ApiError && e.code === "not_found")) throw e;
                      },
                    );
                    await reload();
                  }, "Revoked")
                }
              >
                Revoke
              </ConfirmButton>
            </td>
          </tr>
        ))}
      </Table>
      <div className="m-row">
        <Input
          value={label}
          maxLength={TOKEN_LABEL_MAX}
          placeholder="Who uses it"
          aria-label="Token label"
          size={20}
          onChange={(e) => setLabel(e.target.value)}
        />
        <ChoiceChips
          label="Scopes"
          options={[
            ["read", "Read the feed"],
            ["push", "Push to ingest"],
          ]}
          value={scopes}
          onChange={setScopes}
        />
        <ActButton
          variant="primary"
          icon="plus"
          disabled={!scopes.length}
          run={async () => {
            const t = await v1("POST", "/api/v1/tokens", {
              body: { label, scopes: scopes as ("read" | "push")[] },
            });
            setMade({ token: t.token, note: t.note });
            setLabel("");
            await reload();
          }}
        >
          Make a token
        </ActButton>
      </div>
      {made && (
        <div className="m-panel m-secret" role="status">
          <h4>Copy it now: it won't be shown again</h4>
          <pre className="m-code">{made.token}</pre>
          {made.note && <p className="m-hint">{made.note}</p>}
          <div className="m-actions">
            <Button
              icon="copy"
              onClick={() =>
                navigator.clipboard?.writeText(made.token).then(
                  () => toast("Copied"),
                  () => toast("Couldn't copy: select it and copy by hand"),
                )
              }
            >
              Copy
            </Button>
            <Button variant="ghost" onClick={() => setMade(null)}>
              Done
            </Button>
          </div>
        </div>
      )}
    </Section>
  );
}

function Feed({ base }: { base: string }) {
  const ex = (t: string) => <pre className="m-code">{t}</pre>;
  return (
    <Section
      id="api-feed"
      title="Read the feed"
      description={
        <>
          Text and metadata only. The{" "}
          <a className="rd-link" href={docUrl("FEED.md#event-format-version-1")}>
            feed guide
          </a>{" "}
          describes every field; pushes to webhooks are set up above.
        </>
      }
    >
      <p className="m-line">Live events, as Server-Sent Events; resume with Last-Event-ID:</p>
      {ex(`curl -N ${base}/feed/v1/events`)}
      <p className="m-line">What was said in the last hour, as CSV or NDJSON:</p>
      {ex(`curl "${base}/feed/v1/utterances?since=$(($(date +%s)-3600))&format=csv"`)}
      <p className="m-line">Stations, this node, health and Prometheus metrics:</p>
      {ex(
        `curl ${base}/feed/v1/stations\ncurl ${base}/feed/v1/node\ncurl ${base}/healthz\ncurl ${base}/metrics`,
      )}
      <div className="m-actions">
        {["stations", "node", "alerts"].map((k) => (
          <LinkButton key={k} href={`/feed/v1/${k}`} target="_blank" size="sm" icon="external">
            /feed/v1/{k}
          </LinkButton>
        ))}
        <LinkButton href="/metrics" target="_blank" size="sm" icon="external">
          /metrics
        </LinkButton>
      </div>
    </Section>
  );
}

function Central() {
  return (
    <Section
      id="api-central"
      title="Many places, one central server"
      description="Either way the central server stores, searches and alerts on the text with its own rules and languages; no audio crosses."
    >
      <dl className="m-defs">
        <dt>Pull</dt>
        <dd>
          On the central Wavescribe, open Internet → Other ways → Another Wavescribe → Connect, and
          give this node's URL and a read token.
        </dd>
        <dt>Push, from behind NAT</dt>
        <dd>
          Make a push token on the central server. Then on each place add a connection to{" "}
          <code>http://central:8765/feed/v1/ingest</code> that sends every utterance, every 5 s,
          with the header <code>Authorization: Bearer &lt;token&gt;</code>. Alerts aren't sent: the
          central server raises its own and ignores pushed ones.
        </dd>
      </dl>
    </Section>
  );
}
