# Security

## Reporting a problem

Please report security problems privately, not in a public issue: use **Report a vulnerability**
on the repository's **Security** tab ([the private form](https://github.com/Kaspler/wavescribe/security/advisories/new),
GitHub's private vulnerability reporting). Say what you
found, how to reproduce it, and which version or commit you used. You'll get an answer as soon as
the maintainers can give one; this is a volunteer project, so there is no fixed time.

## What Wavescribe trusts

- **This machine.** The page acts through `/api/v1` with no token. A request with no token is
  given the page's rights only from the machine Wavescribe runs on, naming it in its `Host`
  header (against DNS rebinding; a name it doesn't know is answered 421), and with the
  `X-Wavescribe` header (against cross-site forms and images). Through a proxy, even one on this
  machine, a request is this machine's only when it also carries the control key (`wavescribe
  token`, the agent tools). Anywhere else, the controls need a token: 401 `token_required`
  without one, and 403 `remote_off` for a `control` or `admin` token made for this machine
  alone. Every response forbids framing and sets a Content-Security-Policy. Anyone who can run
  programs on the machine can control Wavescribe: any program there that sends the header and no
  token is answered as the page is. One with neither the header nor a token reads along, as
  another machine on the network does (below). So a token limits a program on another machine,
  or one on this machine that sends a token. An `Authorization` header that holds no `Bearer
  <token>` is refused as a bad token, never taken for a request without one.
- **The local network, read-only without a token.** `serve` listens on this machine only;
  `serve --lan`, or `--host` with an address other machines reach, opens the page to the
  network. The page is plain HTTP with no login. Without a token, other machines can read the
  transcripts of broadcast radio and streams (on the page, and through `/api/v1`'s routes that
  give what was said), never change anything, and never read what was said
  on radio whose kind keeps it on this machine ([docs/RADIO.md](docs/RADIO.md)); a token can let
  them do more (below), and with `serve --allow-remote-ask` they may ask this machine's model
  questions and have it write digests. Use `--lan` only on a network you trust. A request from
  the LAN that names a host must name one a rebinding attack can't use: an IP address, a
  `.local` name, this machine's own name or the public URL's host. Other machines together get
  64 connections, of which at most 32 may follow live events (the page's or `/feed/v1/events`),
  and 4 audio decodes at a time; a connection that sends or takes nothing for 30 s is closed.
  Text of stations no longer configured is not given to other machines, and their alerts reach
  them without the words.
- **Tokens.** A token has scopes: `read`, `push`, `control` or `admin`
  ([docs/API.md](docs/API.md)). A `control` or `admin` token works only from this machine unless
  it was made with `wavescribe token make --remote`; one made that way lets the program holding
  it change things through `/api/v1` from another machine (with an `admin` one, settings and
  tokens too, and stopping Wavescribe). Stopping it (`POST /api/v1/stop`, which
  `wavescribe stop` sends) takes an `admin` token or the page on this machine; from another
  machine, only an `admin` token made with `--remote`. The page (Settings → Connections → *For other programs*) makes `read` and `push`
  tokens; `wavescribe token make` on the Wavescribe machine makes any. An `admin` token is made
  only on the Wavescribe machine; it can make narrower tokens through `POST /api/v1/tokens`,
  from another machine too if it was made with `--remote`. Requests to `/api/v1` are
  rate-limited per token; the page's own requests, which carry none, aren't counted, and all
  that read along with no token, from wherever they come, share one allowance. Each leaves an
  audit line with the route and the token (`cli` for a request with the control key, as a
  command sends, read or not), never what was sent, except the page's own reads answered: a
  `GET` or `HEAD` from this machine with the page's header, no token or control key and nothing
  beyond its route, which the page repeats every second or so. Whatever the page does, and a
  read refused, leaves one. Every push to `/feed/v1/ingest` needs a token, from this machine
  too. Reading
  `/feed/v1` from another machine needs one as soon as a token exists that other machines can
  use (any `read` or `push` token, or a `control` or `admin` one made with `--remote`); until
  then, under `--lan`, the LAN reads the feed as it reads the page
  ([docs/FEED.md](docs/FEED.md)). Only the tokens' hashes are stored. A push token can add text
  only to stations that pushes created (25 per token, 100 in all), and every value it sends is
  checked before it is stored.
- **Behind a proxy or tunnel:** a proxy on the same machine makes its visitors look local. Start
  Wavescribe with `serve --behind-proxy` so every request counts as another machine's: the feed
  and the page's reads then need a `read` token (`--public-read` lets anyone through the proxy
  read the page, and what was said through `/api/v1`, without one). A command on this machine
  that sends the control key (`data/control.key`, which only its user can read) still counts as
  this machine's, so `wavescribe token` and the agent tools keep working. Set the proxy's public
  name as the *Public URL* (Settings → Connections → *For other programs*), and put TLS and
  authentication on the proxy: Wavescribe has none of its own beyond its tokens. Have the proxy
  drop the `Authorization: Basic` header its login adds before it passes a request on: `/api/v1`,
  the feed and the page's reads answer 401 to an `Authorization` header that holds no `Bearer`
  token. Requests that carry
  `Forwarded`, `X-Forwarded-For`, `X-Real-IP` or `Via` are treated as another machine's even
  without the option.
- **Another place for a model.** Every model runs on this machine unless the person chooses
  another place for the assistant (docs/MODELS.md, "Run a job somewhere else"). A key for it is
  kept in the macOS Keychain, or in an owner-only file in `config/keys/` where there is none or
  with `WAVESCRIBE_KEY_STORE=file` (a key file others can read is refused), for the host it was
  entered for. One given as `WAVESCRIBE_KEY_<JOB>` is read once as `serve` or `listen` starts
  and taken out of their environment before they start any program, so none inherits it. A key
  is never written to a settings file, a log or an API answer, and never sent over plain
  `http://` to another computer. That place gets only the lines of kinds of radio that may go
  online, unless it is a program on this Mac running the model here, which gets what the
  built-in model gets (a model that its name or its program says runs elsewhere counts as
  online).
- **Models from the online search.** A model added from the Hugging Face search downloads only
  its weights, settings, tokenizer and vocabulary files, never code, and one whose settings ask
  to run code of its own is neither offered nor loaded. A model added by hand to
  `config/models.local.toml` is the person's own choice and runs as it is
  ([docs/MODELS.md](docs/MODELS.md), "Bring your own model").
- **Not the web.** ffmpeg and ffprobe open a stream URL with web protocols only, so a playlist
  can't point them at local files or sockets. Answers from the station and model catalogues,
  from another Wavescribe's feed and from pushes are size-limited and checked before use.

## What is kept, and who can read it

- **Secrets.** `config/ui.toml` holds what the page set, with the outputs' secrets and header
  values and the tokens this machine follows another Wavescribe with; of the tokens it made, it
  holds only their hashes. Only its owner can read it, and the same goes for the control key
  (`data/control.key`) and for a token `wavescribe token make --out FILE` writes, which is never
  written through a link. `wavescribe api` warns when others can read its token file. A token
  written into `config/stations.toml` by hand is as private as that file is: Wavescribe never
  changes who can read it, and `wavescribe doctor` warns when other accounts can.
- **What was heard.** `data/` is readable by its owner only: the folders Wavescribe makes
  (the home too, when it makes it) are 0700, and the store with its `-wal` and `-shm`, the
  recordings, the logs and the other files it keeps in the home are 0600, the Mac app's
  included. As `serve` or `listen` starts, anything in `data/` that others could read is made
  its owner's alone, and the log says how many folders and files changed (`data_tightened`);
  a link there is neither followed nor changed.
- **Tokens in addresses.** `/api/v1` takes a token only in the `Authorization` header. The feed
  also takes `?token=`, which logs keep wherever the address goes: Wavescribe leaves its value
  out of its own request log and warns, and `POST /feed/v1/ticket` gives a ticket for
  `?ticket=` instead, good once within 60 s. Revoking a token ends the streams opened with it
  and voids its tickets.
- **What leaves.** An output (a webhook, ntfy or a mesh node) sends to its address what its
  filters choose of what may leave this machine ([docs/RADIO.md](docs/RADIO.md)). A webhook's
  or ntfy's request is signed with HMAC-SHA256 when the output has a secret; a message to a mesh
  node carries no signature. A followed station's token goes only to its own address, never
  where a redirect points, and a change of address forgets it unless the change gives a new
  one. Wavescribe sends no telemetry, and switches off what Hugging Face's library would send
  (`HF_HUB_DISABLE_TELEMETRY`); it also sets `ORT_DISABLE_TELEMETRY` before ONNX Runtime loads.
- **The terms of use.** Until they are accepted ([docs/TERMS.md](docs/TERMS.md)), nothing
  receives, downloads, sends or goes online, and what was said isn't given to a token or through
  `/api/v1` (409 `terms`).

Reports about any of these boundaries are welcome.
