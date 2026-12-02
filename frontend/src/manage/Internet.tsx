// Following another Wavescribe's stations, as Internet offers it (shell/InternetPage.tsx): each
// opens the one Keep (shell/keep.ts).
import { useState } from "react";
import { langNameEn } from "../lib/lang";
import { ActButton, Button, Input, Table } from "../components/ui";
import { openKeep } from "../shell/keep";
import { type Any, post } from "../lib/http";

/** Another Wavescribe's stations, followed as text: also the Internet place's Other ways. */
export function RemoteMode() {
  const [url, setUrl] = useState("");
  const [token, setToken] = useState("");
  const [r, setR] = useState<Any>(null);
  return (
    <>
      <div className="m-row">
        <Input
          type="url"
          value={url}
          placeholder="http://other-machine.local:8765"
          aria-label="Its address"
          className="m-grow mono"
          onChange={(e) => setUrl(e.target.value)}
        />
        <Input
          value={token}
          type="password"
          autoComplete="new-password"
          spellCheck={false}
          placeholder="Access code, if it asks for one"
          aria-label="Access code"
          size={24}
          onChange={(e) => setToken(e.target.value)}
        />
        <ActButton
          variant="primary"
          disabled={!url.trim()}
          run={async () =>
            setR(await post("/remote/probe", { url: url.trim(), token: token.trim() || null }))
          }
        >
          Look
        </ActButton>
      </div>
      {r && (
        <>
          <p className="m-hint">
            {r.node.name} · Wavescribe {r.node.version} · {r.stations.length} stations
          </p>
          <Table
            caption="Its stations"
            cols={[
              { label: "Station" },
              { label: "Language" },
              { label: "Running" },
              { label: "", width: "1%" },
            ]}
          >
            {r.stations.map((st: Any) => (
              <tr key={st.id}>
                <td dir="auto">{st.name}</td>
                <td>{langNameEn(st.language)}</td>
                <td>{st.running ? "yes" : "no"}</td>
                <td>
                  <Button
                    size="sm"
                    onClick={() =>
                      openKeep({
                        follow: {
                          url,
                          station: st.id,
                          token,
                          name: `${st.name} (${r.node.name})`,
                          language: st.language,
                          translate_to: st.translate_to,
                          node: r.node.name,
                        },
                      })
                    }
                  >
                    Follow
                  </Button>
                </td>
              </tr>
            ))}
          </Table>
        </>
      )}
      <p className="m-hint">
        For a machine this one can't reach (behind NAT), let it push instead: see Connections.
      </p>
    </>
  );
}
