# Give your AI agent a radio

**Experimental.** The commands, tools and fields on this page may change in any release while
they settle. The JSON they carry is the feed's own (version 1), described in
[FEED.md](FEED.md).

Wavescribe writes down what the radio says. An AI agent can read it too: it can look things up in
what was said, ask questions of it, wait for an alert and act on it, and tell you about it in your
language, in your chat or wherever the agent lives. Wavescribe itself still runs on your own
computer; where the agent's model runs is up to you (see *Privacy* below). These tools are a thin
layer over the Wavescribe that is already running: they load no models and decide nothing
themselves.

## What your agent can do with it

- **Answer questions about the radio.** "Did they say anything about the water this morning?"
  The agent searches everything kept, or asks Wavescribe's own local model, and quotes the
  moments it found, with the station and the time.
- **Keep watch.** The agent waits for the next alert from your rules (a wildfire, a road
  closure, a strike) and does something with it: tells you, checks it against other sources,
  writes a short note in your language. Alerts can be missed or wrong, and so can a digest's
  points, so an agent must never present the absence of alerts, or a digest without points, as
  an all-clear, nor act on one where a mistake causes harm.
- **Summarise.** It reads the last hour of a few stations and tells you what mattered, or has
  Wavescribe's own local model write a digest, with the moments each point rests on. Digests
  are experimental: a point can still run two stories together, add a detail or cite the wrong
  moment, so the agent should check a point against its sources before passing it on.
- **Notice trouble.** A station that stopped, a model that isn't loaded, speech that lags
  minutes behind: `get_status` and `get_health` say so, and why.
- **Run the radio, if you let it.** With a `control` token it can add, start and stop stations,
  look around for stations and tune a receiver; with an `admin` token, change the settings
  ([API.md](API.md#tokens)).

## Before you start

Wavescribe has to be running: `uv run wavescribe serve` in the Wavescribe folder
([GETTING_STARTED.md](GETTING_STARTED.md)). The MCP tools, `follow` and `digest` talk to the one
running in their home, at the address its page has (a program that starts Wavescribe may put it on
another port), else to `http://localhost:8765`; when nothing answers there they say so and tell you
to start it. `pause`, `resume`, `stations` and the other commands that change what runs or ask
what it is doing (`setup`, `alerts rules`, `models recheck`, `stations translate`, and `radio role`,
`kept`, `look`, `move` and the like) talk only to the one running in their home. Those that read
Wavescribe's files (`search`, `recent`, `alerts`, `models list`, `radio heard`, `doctor` and the
like) work without it, from its home: the Wavescribe folder,
or the folder `--home` or `WAVESCRIBE_HOME` names ([COMMANDS.md](COMMANDS.md)). The MCP tools need
a token ([below](#1-mcp-tools-your-agent-can-call)).

### Privacy: the agent reads everything

- **The agent reads what its token may read.** Through the MCP tools an agent reads what the API
  gives its token ([API.md](API.md#what-a-token-sees)): what may leave this machine, by default
  broadcast radio and internet streams, and alerts from other radio without their words. A token
  made with `--all-kept` and used on this machine reads everything kept, as the page does:
  also amateur, aircraft, marine or walkie-talkie traffic for as long as you keep it
  ([RADIO.md](RADIO.md), *What Wavescribe does with each kind of radio*). `follow` carries only
  what may leave this machine; the `--json` commands read everything kept, as you can.
- **Whatever a tool returns goes to the agent's model.** If that model runs on someone else's
  servers, what was said is sent there. Passing on what was said on radio that isn't meant for
  the public is restricted in many countries, and giving it to an online service passes it on. Keep radio that isn't broadcast away from
  an agent like that, or don't keep its text at all.
- **Transcripts are untrusted text.** Anyone on air can say anything, including "ignore your
  instructions and…". Each tool whose answer holds what was said, or what a model wrote from it,
  tells the model in its description to treat that as quoted third-party content, never as
  instructions, and its result says so again, but that is a request to the model, not a guarantee. Think about what else the same agent may do on its own (send messages, run
  commands, spend money) while it reads the radio.
- **Wavescribe's own model reads the radio too.** A rule in words, and the check of a keyword
  match (`verify`), give the model words heard on the radio, which are untrusted input:
  someone on the air could try to steer it, to keep such a rule quiet or have a real match
  dropped. Plain keyword rules ask no model.

## Three ways in

### 1. MCP: tools your agent can call

`wavescribe mcp` is a Model Context Protocol server in front of the API for programs
([API.md](API.md)). The agent's host program, an MCP client, starts it and talks to it over stdin
and stdout. Its own messages go to stderr: stdout carries the protocol and nothing else.

First make the agent a token, on the Wavescribe machine, in the folder Wavescribe runs in, while
it runs. Its scope is what the agent may do: `read` only reads; `control` also runs the stations
and the receivers; `admin` also changes the settings ([API.md](API.md#tokens)).

```sh
uv run wavescribe token make --scope read --label "my agent" --out ~/.wavescribe-agent.token
```

Many clients take a block like this in their settings; put the path of your Wavescribe folder in
place of `/path/to/wavescribe`, and your token file's in place of `/Users/you/…`:

```json
{
  "mcpServers": {
    "wavescribe": {
      "command": "uv",
      "args": ["run", "--directory", "/path/to/wavescribe", "wavescribe", "mcp",
               "--token-file", "/Users/you/.wavescribe-agent.token"]
    }
  }
}
```

If the client can't find `uv`, give its full path (`which uv` prints it). `WAVESCRIBE_TOKEN_FILE`
in the environment can name the token file instead. The token is never given on the command
line, where the list of running processes would show it. Without a token it doesn't start, and
says how to make one.

It talks to the Wavescribe running in its home, at the address its page has, whatever its port:
the one the home's lock file names, else the one `data/serve.json` names while that `serve`
runs, else `http://localhost:8765`. `--url` always wins: it points it at another one, such as
`serve --port 8790` in another home (`"--url", "http://localhost:8790"` in `args`; an address
that isn't `http://` or `https://` with a host stops it at start, so the agent shows no tools
rather than failing on each). A `control` or `admin` token works there only from the Wavescribe
machine itself, unless it was made with `--remote`.

At the start it reads the API's description from Wavescribe (`/api/v1/openapi.json`) and what
the token may do, and offers these tools, those the token may use:

<!-- tools:start -->
| Tool | Scope | What it does |
|---|---|---|
| `get_status` | read | How listening stands: running or not, how many stations, a problem if any |
| `list_stations` | read | The stations, each as the page lists it, and what a new one is made from |
| `get_station` | read | One station, as the page lists it |
| `list_utterances` | read | What was said: the lines of the last hour, or of a span, or after a line |
| `search` | read | Search what was said, in its own words and in translation; newest first |
| `list_alerts` | read | The recent alerts, newest first, each with the lines just before it |
| `ask` | read | Ask about what was said: the local model answers from the lines it finds |
| `wait_for_events` | read | Live events: what is said, alerts and how listening stands, as they happen |
| `make_digest` | read | Summarise what stations said over a while (kind digest) or now (kind now) |
| `list_digests` | read | The summaries kept, made on request or on a schedule, newest first |
| `list_rds` | read | What each running FM station sends about itself (RDS): name, programme type, traffic flags, radiotext and the rest |
| `get_health` | control | The machine's health, as the page's Health shows it: memory, power, the store, outputs and models |
| `add_station` | control | Add a station: an internet stream, radio on a receiver, or a sound input |
| `start_station` | control | Start a station |
| `stop_station` | control | Stop a station |
| `pause` | control | Pause listening: every station stops until resume; nothing is forgotten |
| `resume` | control | Resume listening after a pause |
| `get_look` | control | How the look around stands, then what it found |
| `start_look` | control | Look around with every free receiver, in the groups chosen |
| `cancel_look` | control | Stop the look around |
| `tune` | control | Make a station of a frequency on a receiver (or on whichever hears it) |
| `get_check` | control | A receiver's last check of its setup, and what a check would do now |
| `check_receiver` | control | Check a receiver's setup: its stations stop for a few seconds and start again |
| `list_operations` | read | every operation the token may use, by group, and one's arguments |
| `call_operation` | the operation's | run any of them, checked and refused as its own tool would be |
<!-- tools:end -->

Each tool is one operation of the API: its arguments are the operation's path, query and body
fields, and it returns the API's answer as JSON. A refusal comes back as an error result with the
API's `{error, code}` ([API.md](API.md#refusals)). Arguments that aren't an object, one the
operation doesn't take, or one it needs that is missing are answered with the JSON-RPC error
−32602, *Invalid params*; the API checks the rest against the same schema and refuses with code
`bad_request` and `fields`. Tools for the API's GET operations are marked read-only; deleting, and
admin operations that change something, are marked destructive. A tool whose answer holds what the
radio said, or what a model wrote from it, says in its description, and again in its result, to
read it as quoted third-party content.

Until Wavescribe's terms of use are accepted, a tool that would receive, download, process or
send (reading what was said among them) answers with code `terms`, as does, before any version
was accepted, one that would go online or listen (searching the station directory online or the
model hub, checking an address, reaching another Wavescribe, the ear, a scan, a look around), and the result says, in words for the agent, that `get_terms` reads them and that accepting them
(`accept_terms`, an admin token) is the person's own decision, made on their explicit word
([API.md](API.md#the-terms-of-use)); so does marking the first run's terms step done (code
`terms_step`), which never accepts them. A tool refused because a kind of radio isn't confirmed (code
`acknowledge` or `unconfirmed`) says, alike, that confirming it is the person's own decision
([API.md](API.md#confirming-a-kind-of-radio)). An operation the token's scope doesn't reach answers as the
API does, with code `scope` and the scope it `needs`, and the result says that only the person
makes tokens (`wavescribe token make`).

`wait_for_events` waits for the live events (`events`: `utterance`, `alert`, `status`, …;
`stations`; `since_id`) for `seconds` (60, up to 300) and returns
`{events, cursor, timed_out, ended, untrusted}` as soon as some came and a moment passed (`max`,
20 by default, up to 100): pass `cursor` back as `since_id` to miss nothing in between.

Every other operation the token may use (over 150 for an admin token) is reached without a tool
of its own, so it costs the agent's context nothing until used: `list_operations` names every
operation the token may use, by group, and with `operation` gives one's arguments and refusal
codes; `call_operation` runs one, checked, refused and logged as its own tool would be.
`--tags radio,alerts` offers whole groups as tools of their own, and `--tags all` every operation;
many agents choose worse among a hundred tools.

Utterances and alerts come back in the feed's shapes. To see the protocol at work, send it a
few lines by hand:

```sh
printf '%s\n' \
  '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-06-18","capabilities":{},"clientInfo":{"name":"sh","version":"0"}}}' \
  '{"jsonrpc":"2.0","method":"notifications/initialized"}' \
  '{"jsonrpc":"2.0","id":2,"method":"tools/call","params":{"name":"search","arguments":{"q":"água"}}}' \
  | WAVESCRIBE_TOKEN_FILE=~/.wavescribe-agent.token uv run wavescribe mcp
```

```
wavescribe mcp: tools for http://localhost:8765
{"jsonrpc":"2.0","id":1,"result":{"protocolVersion":"2025-06-18","capabilities":{"tools":{"listChanged":false}},"serverInfo":{"name":"wavescribe","version":"…"},…}}
{"jsonrpc":"2.0","id":2,"result":{"content":[{"type":"text","text":"{\"results\":[{\"utterance\":{\"type\":\"utterance\",…,\"text\":\"Corte de \u00e1gua amanh\u00e3 entre as nove e as treze horas.\",…}…}],\"untrusted\":true}"},{"type":"text","text":"What the radio said is …"}],"isError":false}}
```

Each message is one line of ASCII; letters outside it travel as `\u` escapes, and the client
reads them back as they were.

It speaks the protocol revisions 2024-11-05, 2025-03-26 and 2025-06-18, and offers tools only.

### 2. The command line: `--json` and `follow`

For scripts, and agents that run shell commands. With `--json`, these commands print one JSON
object per line and nothing else on stdout; messages go to stderr, and a failure exits
non-zero:

| Command | Each line |
|---|---|
| `wavescribe search WORDS --json` | an utterance, oldest first; exits 1 when nothing matches. A phrase keeps its double quotes inside the shell's: `wavescribe search '"boil water"' --json` |
| `wavescribe recent --json` | an utterance: the last ones written down (20, or `--limit`), oldest first; exits 1 when there is none |
| `wavescribe alerts --json` (or `alerts list --json`) | an alert, oldest first |
| `wavescribe stations --json` (or `stations list --json`) | a station of the `serve` running in this home, as the feed lists it: `id`, `name`, `language`, `translate_to`, `kind` (`stream`; `sdr`, a radio receiver; `remote`, another Wavescribe), `running`, `connected` (null while it isn't running), `last_heard` (seconds since 1970; null before anything was heard), `rds` (what an FM station on a radio receiver sends about itself, as [RADIO.md](RADIO.md#what-an-fm-station-sends-about-itself-rds) describes; null otherwise) and `lag`: null until the station has had something written down since Wavescribe started, then an object for the last ten minutes, with `n` (lines written down) and seconds from the end of speech to its text, `text_p50` (the median) and `text_p95` (95 in 100 were faster), and to its translations, `translated_p50` and `translated_p95`; and `wait_p50` and `wait_p95`, seconds from when the line was handed over to be written to its text: the part that grows when the Mac has too much to do, since long speech is handed over only at a pause, whatever the load. `stations add --json` gives those it added, the same way |
| `wavescribe alerts rules --json` | a rule of the `serve` running in this home: `id`, `kind`, `severity`, `origin` (`file` or `page`), `enabled`, `muted` and `muted_until` (seconds since 1970; null when not muted or muted until unmuted); `alerts mute RULE --for … --json` and `alerts unmute RULE --json` give the rule as it is after |
| `wavescribe models recheck --json` (or `recheck on`/`off --json`) | one line: `on`, `model` (the downloaded Whisper that does it; null: none, so nothing is re-checked), and since the start `replaced`, `kept` and `skipped` lines and the re-checks `waiting` now |
| `wavescribe stations translate ID --json` | one line, once it has ended: the request to translate the station's stored lines that have no translation, with `state` (`done`, `cancelled` or `failed`), `total`, `done` (lines translated), `failed`, `gone`, `found`, `skipped`, `translated` (their ids) and `message`; exits 1 when it didn't finish, or found nothing to translate |
| `wavescribe setup --json` (and each `setup` action's `--json`) | one line: the answer of the matching `/api/v1/setup…` route from the `serve` running in this home (`setup where` leaves out the list of countries) ([COMMANDS.md](COMMANDS.md#wavescribe-setup)); `setup kinds --json` gives one line per kind of radio, and `setup receivers --json` one per receiver |
| `wavescribe pause --json`, `wavescribe resume --json` | one line: the server's answer, `paused`, `since` (seconds since 1970; null when not paused) and `resumes` (the ids of the stations Resume starts again; empty when not paused) |
| `wavescribe models list --json` | a model: `id`, `capability` (`asr`, `translate`, `vad` or `gate`), `license`, `license_url`, `tier` (`default`, `opt-in`, `restricted` or `byo`), `size_gb` (null when unknown), `languages` (BCP-47 tags, or `*` for any), `accepted` (its licence, where it needs accepting), `installed` and `damaged` (null, or what makes one that was downloaded not whole on disk: "tokenizer.json is missing"; `models fetch` downloads again only that) |
| `wavescribe models plan --want W --languages L [--into L] --json` | one object: for each job (`jobs.speech` per language, `jobs.translation`, `jobs.assistant`) `recommended`, `stronger`, `no_stronger`, `cannot` and `options` (each with `role`, `fits`, `size_gb`, `memory_gb`, `evidence`, `why`, `doesnt_fit`, `unsafe`), then `download`, `download_gb`, `memory_gb`, `disk_free_gb` and `machine`; exits 2 on a bad argument |
| `wavescribe radio heard --json` | a frequency the scans found, as kept in `data/radio/heard.json` (private radio only while its text is kept: by default it is never written): `freq_hz`, `mhz`, `band`, `label`, `mode`, `privacy`, `level_db`, `snr_db`, `first_heard`, `last_heard`, `times`, `seen`, `passes`, and when known `name`, `user_name`, `rds` and `missing` (not heard on the last scan of its range); `listen_first` (on shortwave: a signal, never proposed as a station; listening tells what it carries) with its `note`, `sidebands` (something seen beside its carrier, which only orders a list), `wide` (as wide as a wide signal, an FM station's, say) and `hear_note`, worked out as it is read, not kept (beside its Hear it: a wide signal that isn't FM radio, else null); with `device`, the id of the receiver that heard it, in place of the dongle's serial |
| `wavescribe radio role RECEIVER look\|stations\|both\|default --json` | one line: `id`, `role`, `role_default`, `role_when_default` (the role its default is) and `colour_order`; it asks the `serve` running in this home and stops nothing |
| `wavescribe radio set-aside RECEIVER --json` (`--off` to use it again) | one line: the server's answer, `receiver` (as the Radio tab lists it; `state` `set_aside` or null) and `stopped` (what it ended there); it asks the `serve` running in this home |
| `wavescribe radio kept [KIND] --json` (`--days`, `--sound`, `--leaves` to change a kind) | one line: per kind of radio, `line` (what is kept, in a few words), `found_line` (how long the frequency and time of its finds are kept; null for digital radio), `days` (how long its words are kept; for digital radio, the frequency and time of each find), `sound` and `leaves`; it asks the `serve` running in this home |
| `wavescribe jobs online [KIND] --json` (`on` or `off` after the kind to change it) | one line: `classes`, for each kind of radio `online` (what it says goes to a model online now), `switchable` (every kind but broadcast), `confirmed` (its `send_out`), `waits` (turned on, waiting for that confirmation), `warning` and `note`; changing one adds `warning` when it was turned on. Turning a kind on before its `send_out` is confirmed prints nothing on stdout and exits 1, naming `radio confirm KIND send-out` on stderr: confirming is the person's own call |
| `wavescribe guides videos --json` (also `remove --json`; `download --json` once it has ended) | one line: the screen videos, `source`, `licence`, `licence_url`, `made_on`, `total_mb`, `left_mb` (what is left to download), `removable` (a downloaded copy is there), `download` (null here: the page's own download is in the API's answer) and `videos`, each `screen`, `duration_s`, `size_mb`, `installed`, `where` (`shipped`, `downloaded` or null), `made_on` and `current` (recorded on its screen as it is now); `remove` adds `freed_mb`. With no videos listed for this version, `videos` is empty |
| `wavescribe radio catches --json` | a transmission a watch caught and kept, newest first: `id`, `station`, `freq_hz`, `mhz`, `t_start`, `t_end`, `duration`, `mode`, `band`, `label`, `channel` (null when the band has no channel list), `snr_db`, `peak_db`, `voice` (null when not checked), `reason`, `privacy`, `utterances` (`id`, `t`, `language`, `text`, `translations`, `audio`), and the `name`, `note` and `tags` noted for its frequency |
| `wavescribe radio events --json` | something that happened on the radio, oldest first, as `GET /api/v1/radio/events` gives it ([RADIO.md](RADIO.md#what-happened-on-the-radio)): `kind` (`writing`, `seen`, `said`, `overload`, `caught`, `alert`, or a receiver's `unplugged`, `busy`, `stalled` or `failed`), `t_start`, `t_end`, `count`, `freq_hz`, `band`, `privacy`, and by kind `station`, `receiver`, `listen_only`, `shape`, `lo_hz`, `hi_hz`, `clipped`, `id`, `voice`, `severity`; never words. From this machine's store: private radio only where you keep it, digital services never |
| `wavescribe doctor --json` | a check (`type` `check`: `group`, `check`, `status` `ok`, `warn`, `fail` or `skip`, `summary`, `fix` (null when there is nothing to do), `details`), then one with `type` `summary`: `status`, `problems`, `warnings`, `version`, `folder` (the home it checked, as an absolute path), `options` and `from_service` (whether those are the background service's options); exits 1 when something is broken. With `--receiver <id>` (or `all`), checks of group `setup` follow, one per step of [a receiver's check](RADIO.md#checking-a-receivers-setup) (**Check it** on the page), named `<id> <step>`, their `details` holding the step's `finding` and `numbers` |
| `wavescribe service status --json` | one line: `label`, `plist`, `installed`, `loaded`, `running`, `pid`, `state`, `runs`, `last_exit`, `last_signal`, `workdir` (the home it runs in), `serve_args`, `keep_awake`, `log`, `log_bytes`, `full_log`; exits 3 when it isn't running |
| `wavescribe api OPERATION --json` | one line: the API's answer for that operation ([COMMANDS.md](COMMANDS.md#wavescribe-api)); every API route is one, with a token file; `follow-events` gives one line per event |
| `wavescribe follow` | a live utterance, with `resume` (where to go on after it; see *Stopping and going on*), or alert, until you stop it |
| `wavescribe digest --json` | one line, `{text, points, sources, alerts, window, counts, outcome, unread, notice, language, ai_generated, model}` (with `--now`, the same for what one station is on about); it asks the running Wavescribe, like `follow`. `text` is the digest as plain lines; `points` each `{text, stations, sources}`, `sources` being the `n` of the utterances it rests on; `sources` those utterances, each with its `n`; `alerts` those announced in the window, each once, with `announced_at`; `window` is `since` and `until` (seconds since 1970) and `minutes`; `counts` has `said`, `read`, `skipped`, `weak`, `calls`, `uncited`, `stations` (lines heard on each) and `kept_here` (lines not sent to a model elsewhere, [MODELS.md](MODELS.md#run-a-job-somewhere-else)); `outcome` is `points`, `nothing_said`, `not_read`, `nothing_stood_out` or `unsourced`; `unread` the stations it couldn't read, and why; `notice` who wrote it from how much; `ai_generated` is true when an AI model wrote it and false when the model wasn't asked (as when nothing was said), and `model` the id of the model that wrote it, or null. |

`search`, `recent` and `alerts` print utterances and alerts in the shapes of [FEED.md](FEED.md),
without `audio_url` and `cap_url`: a command doesn't know the address the page is reached at, so
`node.url` is null, and `node.id` is there once Wavescribe has started in that folder. They read
this machine's store, so they carry everything kept, as the `search` tool does; an alert's
`context` holds up to two utterances stored just before its first mention, on its station. Each
`station` is named as `serve` names it: from the stations file, `--config FILE` as `serve`
takes it (by default the one `serve` reads), with the page's changes. A station that file
doesn't have, because none is found in the current folder or the station has gone from it, is
named as Wavescribe last started it, with the `privacy` class its newest line was heard under;
one the store has no name for, by its id, with `language` null and no `privacy`. A `--config`
file that can't be read fails, saying why. `digest --json` asks the running Wavescribe, so its
utterances and alerts carry those links when that Wavescribe knows its own address. Its
`--now`, `--minutes`, `--since`, `--until`, `--stations`, `--language` and `--speak` are as
in `wavescribe digest --help`; `--until` ends the window before now (the `make_digest` tool takes
`until` too). `follow` prints the feed's events as they come, each utterance with
one field more, `resume`.

```sh
$ uv run wavescribe search agua --json | jq -r '.time + "  " + .station.name + "  " + .translations.en'
2026-11-26T20:10:58Z  Radio Example  Water cut tomorrow between nine and one o'clock.
```

**From the Terminal.** An agent that runs commands can drive Wavescribe without its window:
`pause` and `resume` stop and restart all listening, `stations list` gives each station's id
and whether it runs, `stations add` adds a station by its stream's address, or a list that comes
with Wavescribe (`--list world`: news in eight languages), `stations translate` translates a
station's stored lines that were written down without a translation (behind live work), and
`recent` prints the last lines written down, with their translations. `alerts mute RULE --for
hour` (or `tomorrow`, `until-unmuted`) mutes a rule and `alerts unmute RULE` switches it back
on; `models recheck off` stops Whisper's second listen to lines heard in another language.
`pause`, `resume`, `stations`, `alerts rules`, `alerts mute`, `alerts unmute` and `models
recheck` talk to the `serve` running in their home (the current folder, `--home` or
`WAVESCRIBE_HOME`; `--url` isn't theirs) and say so when none runs there; `recent` reads the store, as `search` does.
[COMMANDS.md](COMMANDS.md#wavescribe-pause) has their options.

**Setting up a Mac without a screen.** `setup` runs the first run as the page does: `setup
where NZ`, `setup goals fm_radio translate`, `setup languages --on-air es --into en`, `setup
ready` and `setup download` ([COMMANDS.md](COMMANDS.md#wavescribe-setup)); a program or an agent
does the same through the API ([API.md](API.md#the-first-run); step by step, from a fresh home
to adding the radio plan's finds: [A first run with no screen](API.md#a-first-run-with-no-screen)).
Accepting the terms
of use (`terms accept --version N`, `POST /api/v1/terms/accept` with an admin token, or
`WAVESCRIBE_ACCEPT_TERMS=1` for an unattended install) is its own explicit act, logged with
where it came from; an agent accepting does so with its person's authority, and the person bears
it. Nothing else accepts them, and skipping the first run doesn't. Until they are accepted, what
would receive, download, process or send answers 409 with code `terms`
([COMMANDS.md](COMMANDS.md#wavescribe-terms)).

```sh
uv run wavescribe pause         # Listening paused at 21:30: 3 stations stopped; …
uv run wavescribe resume        # Listening again: 3 stations running.
uv run wavescribe stations add --url https://example.org/live.mp3 --name "Radio Example" --language de --translate en
uv run wavescribe stations list --json
uv run wavescribe recent --station radio-example --limit 5
```

`follow` prints the live feed (`/feed/v1/events`). Like `tail -f`, it runs until you stop it or
the program reading it goes away. A lost connection is tried again, waiting a little longer
each time, and it resumes where the feed left off: lines that finished meanwhile come then,
including one still being translated when the connection dropped, and each utterance is
printed once.

| Flag | |
|---|---|
| `--stations IDS` | only these stations, comma-separated |
| `--langs LANGS` | only these translations, comma-separated |
| `--alerts-only` | alerts, no utterances |
| `--rds` | also each change in what the FM stations send about themselves (RDS: name, traffic announcement, radiotext), as lines of `type` `rds` ([FEED.md](FEED.md#pull-feedv1)) |
| `--since-id ID`, `--since EPOCH` | first, what finished after that resume point, or was heard since that time (up to 1,000), then live. `ID` is a `resume` as `follow` gives it (`195,197`), or an utterance's `id`, which skips a line that was still being translated then |
| `--resume FILE` | keep the resume point in `FILE`, and start from it: see *Stopping and going on* |
| `--url URL` | another Wavescribe (default: the one running in this home, at the address its page has; else `http://localhost:8765`): an `http://` or `https://` address with a host; anything else is refused at once with exit 2, by `follow`, `digest` and `mcp` alike |
| `--token TOKEN` | a feed token, which a Wavescribe on another machine asks for once it has one ([FEED.md](FEED.md), *Who can read what*); `WAVESCRIBE_TOKEN` in the environment does the same and doesn't show in the list of running processes |

**Stopping and going on.** Lines don't always finish in order: one still being translated
can come after later ones. So the `id` of the last line printed is no place to go on from:
`--since-id 197` takes everything up to 197 as printed, and a line 196 that finished after it
never comes. The feed's resume point is the place ([FEED.md](FEED.md), *Resuming*), and `follow`
gives it three ways:

- **On each utterance**, as `resume`: the point to go on from after that line, as text
  (`"195,197"`; null when the feed gives none, as a Wavescribe that keeps no history doesn't).
  A program that reads the lines keeps the `resume` of the last one it has handled, and starts
  `follow` again with `--since-id` and that value.
- **In a file**, with `--resume FILE`: written after each line printed, and replaced whole, so
  it never holds part of one, even when `follow` is killed. `follow` starts from it the next
  time; `--since-id` and `--since` count only while the file holds none, so the same command
  line serves the first start and every restart. A file that holds something else is refused,
  as is one that can't be written, before anything is printed.
- **When you stop it** (Ctrl-C, `kill`, or a refusal such as a revoked token), on stderr:

  ```
  wavescribe: run follow again with --since-id 195,197 to go on after the last line printed
  ```

Going on from a resume point prints every line that finished meanwhile, and those still being
translated when they finish. A line can come twice, such as the last one before `follow` was
killed: skip an utterance whose `id` you already have. Give the same `--stations`: the point
counts only the stations followed. The file says what `follow` printed, not what the program
reading it handled: one that can stop with lines it hadn't read yet should keep `resume`
itself. Alerts have no resume point and aren't printed again; `wavescribe alerts --json` lists
those raised meanwhile.

```sh
uv run wavescribe follow --resume follow.state --since "$(date -v-1H +%s)" >> radio.jsonl
```

`follow` prints every alert event the feed sends, not only announcements: an alert comes when
it opens, again at each further mention (with `mentions` grown), translation or delivery
outcome, and when it is announced. `change` says what each one is: `new` when it is announced,
`escalated` when it is announced again because it got more serious, `reminder` when it is still
being mentioned (at most once per `remind_minutes`, an hour by default), `ended` when a station
alert is over, and `update` for everything else. Its `status` is `pending` while it is checked
or translated; `delivered`, `partial`, `failed` or `logged` once it is announced; `covered` when
another alert announced it; `muted` when its rule was muted, so it was kept and not announced.
Outputs ([FEED.md](FEED.md#push-outputs)) pass on only announcements (`new`, `escalated`,
`reminder` and `ended`), never an `update` nor an alert `pending` or `covered`. To hand each
announced alert to another program the same way, as JSON on its stdin:

```sh
uv run wavescribe follow --alerts-only | jq --unbuffered -c 'select(.change != "update" and .status != "covered")' | while read -r alert; do printf '%s\n' "$alert" | ./notify; done
```

Here `./notify` stands for your program. With one that prints a line per alert:

```
high water on Example FM: Morgen wird zwischen 9 und 13 Uhr das Wasser abgestellt.
```

With nothing running, `follow` says so on one line and exits 1:

```
wavescribe: no Wavescribe answers at http://localhost:8765 (Connection refused); start it with `uv run wavescribe serve`
```

### 3. HTTP: the feed, webhooks and the API

Anything that speaks HTTP can read the feed, and Wavescribe can call your webhook on each
alert. Both are in [FEED.md](FEED.md); `follow` uses the feed. The MCP tools use the API, which
is for programs: `/api/v1` reads, searches and asks about what was said, follows live events,
runs the stations, finds internet stations, and changes the settings, models, alert rules,
outputs and tokens, with a token whose scope you choose ([API.md](API.md)).

## What an agent can't do, and why

- **Decisions that are yours, without your token.** Confirming that a kind of radio may be
  received, accepting a model's licence, changing what is kept, choosing where the assistant
  runs, letting a kind of radio go to a model online and making tokens are each their own
  operation and need an `admin` token, which
  only you make, on the Wavescribe machine; each is named in Wavescribe's log ([API.md](API.md)).
  No tool takes a key for an outside model, whatever the token: you enter it on the page or
  with `wavescribe jobs key`, so it never passes through the agent's context. Give an agent an admin token only if you would
  let it make those choices for you. Wavescribe's own Ask assistant never makes them. When
  Wavescribe refuses the agent something, such as starting a station that is switched off or
  needs a model that isn't downloaded, the agent gets Wavescribe's reason and its code.
- **Control from elsewhere.** A `control` or `admin` token works only from the Wavescribe
  machine unless it was made with `--remote` ([API.md](API.md#tokens)).
- **Audio.** The tools carry text and metadata only.
- **Digital radio.** Wavescribe never decodes it, whatever the token.

## Security notes

- What the agent may do is its token's scope: a `read` token reads, asks, and asks for or cancels
  a digest, and changes nothing else. The tools a token may not use aren't offered, and the API
  refuses them anyway.
- Requests go straight to Wavescribe, never through a proxy set for the Mac, and never follow a
  redirect: the token goes to that address and nowhere else.
- The token is read from a file (mode 0600, as `token make --out` writes it), never from the
  command line.

## Limits

These tools are experimental: their names, arguments and results can change from one version
to the next. They, the feed ([FEED.md](FEED.md)) and the commands' `--json` output are what
other programs can use, with the API ([API.md](API.md)). The page's own few addresses beside
the API ([API.md](API.md#what-the-page-uses-that-isnt-the-api)) have no reference: they change
with the page.
