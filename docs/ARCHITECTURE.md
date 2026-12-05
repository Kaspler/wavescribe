# Architecture

How Wavescribe is built: its layers, the rule that keeps them apart, how a line of speech moves
through it, and the decisions behind it. What Wavescribe does is in the guides
([GETTING_STARTED.md](GETTING_STARTED.md), [RADIO.md](RADIO.md), [API.md](API.md),
[FEED.md](FEED.md), [COMMANDS.md](COMMANDS.md)), the numbers behind the decisions are in
[MEASUREMENTS.md](MEASUREMENTS.md), and where things live and how to test them is in
[CONTRIBUTING.md](../CONTRIBUTING.md). When a layer, an interface or a decision changes, this
file changes in the same commit.

## The picture

```
 edges   the page · /api/v1 · /feed/v1 · the CLI · MCP tools
           │  App: one serve session
 ┌─ flow: pipeline.py, one source per station, with the modules on the right ────────────────┐
 │ stream: ffmpeg (HTTP, HLS) ─► PCM 16 kHz                               sources            │
 │ radio:  rtl_sdr IQ, one pipe per dongle ─► WFM + RDS, NFM, AM          sources, dsp       │
 │    ▼                                                                                      │
 │ VAD ─► utterance ─► gate: speech or music ─► hiss measured (wide FM)   segment, gate      │
 │    ▼                                                                                      │
 │ ASR worker, priority queue ─► hallucination filter ─► weak flag        asr                │
 │    ▼                                                                                      │
 │ transcript (source language) ─► rules ─► alert ─► actions, outputs     rules, alerts      │
 │    │                                       ▲  checked translations,                       │
 │    ▼                                       │  waited for a bounded time                   │
 │ LLM queue: translations, rule checks, Ask, summaries                   translate          │
 └───────────────────────────────────────────────────────────────────────────────────────────┘
               ▼
 parts   Store: SQLite with FTS5, and the speech archive (Opus)
 domain  config, events, refusals, the band plan and its kinds of radio, DSP, clocks
```

Alerts read the source-language text and never wait for a translation. Translation, questions
and summaries share one LLM queue, off the alert path. Everything kept lands in one SQLite
store, which the page, the feed, the API and the CLI read.

Each line goes through the same stages under `listen` and `serve` (`build.Bus`): it is kept
(the store gives its id), judged (the keyword rules, then the LLM rules) and shown (the page's
live line); once translated, the store keeps the translations and it is finished (the page's
final line, `listen`'s printer), then sent on as the store gives it back (`serve`'s outputs).
One step that fails is logged and stops none of the others.

## Layers

Python, bottom to top. A module may import its own layer and the ones below, never one above.

1. **Domain types and helpers:** what every layer may know. `config.py`, `events.py` (the one
   event shape), `refusal.py`, `home.py`, `clock.py`, `settings.py`, `dsp/` (the demodulators
   and RDS), and the radio's rules: `radio/bandplan.py` (bands, regions, the kinds of radio and
   what a caller is given of them), `radio/confirmations.py`, `radio/kinds.py`,
   `radio/scope.py`, `radio/marks.py`, `radio/found.py`, `radio/antennas.py` and the other
   modules `PLACES` names as domain. A top-level module not listed there is a domain helper.
2. **Store, sources and models:** the parts that hold data or talk to a device or a model.
   `store.py`, `sources/`, `asr/`, `translate/`, `gate/`, `segment/`, the model registry and its
   files (`registry.py`, `modelfiles.py`, `modelfetch.py`, `modelload.py`, `modelremove.py`,
   `mlxmem.py`), `models/` (the backends that run models, by name, and what each can do),
   `downloads.py`, `system.py`, `catalog/`, `outside/` (where the assistant runs)
   and `radio/holders.py`.
3. **Pipeline and radio:** the work that joins the parts. `pipeline.py` with its workers in `workers/`, `build.py` (what
   `listen` and `serve` both run, built one way: the keys, the store, the alerter, the bus
   each line goes through and the pipeline), `rules/`, `alerts/`, `outputs.py`, `mesh.py`,
   `remote.py`, `ask.py`, `digest/`, `translate/later.py`, `outside/assistant.py` and `radio/`
   (scans, the receivers and their sessions, the keeper, the ear, the hand tuner, marking what
   the detectors see).
4. **The app:** `app.py` (`App`, one serve session: it builds the radio, and the keys, the
   alerter and the pipeline through `build.py`, and applies what the page changes), with
   `admin.py`, `setup.py` and `trials.py`.
5. **Edges:** the ways in. `web/` (the server, `/api/v1`, `/feed/v1`), `agent/` (the MCP
   server and the commands that reach a running serve), `cli.py`, `api_cli.py`, `token_cli.py`,
   `doctor.py`, `service.py` and the `cli` modules of `radio/`, `digest/` and `outside/`.

The page, bottom to top: `src/lib/` (shared logic, no components), `src/components/` (shared
parts), each area's folder (`radio/`, `manage/`, `reading/`, `journey/`…), then `App.tsx` and
`main.tsx`. An area may use `lib/` and `components/`; neither may use an area.

## What the layer check enforces

`scripts/check_layers.py` reads every import and fails on one that points up:

- **Every import counts:** at the top of a module, inside a function, or under `TYPE_CHECKING`.
  On the page, every relative import of a `.ts` or `.tsx` file under `frontend/src/`.
- **A module's layer** is the longest prefix of its name listed in `PLACES` (`radio.bandplan`
  is domain though `radio` is flow); a top-level module not listed is domain.
- **The older upward imports** are listed in `scripts/check_layers_allowed.txt`, and the list
  only shrinks: an upward import not on it fails, and so does a line whose import is gone, until
  `python3 scripts/check_layers.py --write` drops it, so it can't come back unnoticed.
- **A line added to the list** carries its reason after ` # `; the commit checks refuse one
  without. A module the commit renames takes its lines with it under its new name.

CI runs it before the tests. The fix for a new upward import is to move what both modules need
down a layer, or to pass it in from above; a module placed in the wrong layer is moved in
`PLACES`.

The rest of CONTRIBUTING's *Layers and state* has no check of its own: a request is parsed at
the edge, so code below it takes typed values, never the request's dict; a function takes what
it needs, not the whole `App`; nothing reads another object's `_private` field; no mutable state
sits at module level; and nothing waits on a thread or does IO while holding a lock.

## One process, its threads and queues

`wavescribe serve` (and `listen`, without the page) is one process with threads:

- **A source thread per station:** an ffmpeg subprocess for a stream, the capture program of
  a sound input, or a channel of its dongle's one `rtl_sdr` pipe. A dongle opens in one process at a time, so every consumer of a
  dongle reads the same pipe on that dongle's thread: the stations' channels, a watch (every
  channel of a window at once), the receiver's session (its waterfall and detectors), the hand
  tuner and the ear (what plays by hand). On the station's thread the VAD cuts speech into
  utterances, the gate (YAMNet) drops songs, and a broadcast FM utterance is measured for hiss,
  before it is queued for the speech model.
- **One ASR worker** owns the speech model and takes utterances from a priority queue (station
  priority, then arrival; Whisper's second listen to a line heard in another language after all
  of them, and a probe of what the detectors saw last). The hallucination filter checks each
  transcript, a line heard through hiss is flagged `weak`, and the keyword rules read it on this
  thread, before anything else sees it, so rules are never behind translation.
- **One LLM queue**, on the translation thread or on the assistant's place when the person chose
  another (`outside/`). It does one thing at a time, in this order: model loads, an alert's
  translation, the check of a keyword match, word suggestions for a rule being written, a
  question, the station lines by station priority, a summary's calls, lines translated
  afterwards on request, and last an LLM rule's pass over recent speech. Work that has waited
  its time moves up (a summary after 2 minutes, a rule's pass after 60 s), so nothing waits for
  ever.
- **The web server** (`http.server.ThreadingHTTPServer`, a thread per request) and the hub that
  pushes live events to the page and the feed as Server-Sent Events (`web/server.py`, `WebHub`).
- **Output threads**, one per webhook or push, and one thread that runs an alert's actions one
  at a time, so speech never overlaps.

MLX arrays are bound to the thread that made them, so each worker loads its own model. Models
load when a running station first needs them, one load at a time across the process, and a
speech model no running station uses is unloaded after five idle minutes. MLX's cache of freed
memory is held to 1 GB and cleared around every load (MEASUREMENTS.md).

Every queue is bounded. When one is full, more urgent work takes the place of the least
important station's newest entry; a station line that waits 5 minutes for translation is stored
untranslated; and before that, translation pauses one station at a time, the least important
first, and resumes it once the rest catch up. A line left untranslated carries
`untranslated:<language>:<why>`, so overload is shown and shed, never hidden; the person can ask
for it to be translated afterwards.

## Interfaces

The seams between the parts, and what fills each. `AudioSource`, `Segmenter`, `Gate`,
`Transcriber`, `Translator` and `Actions` are Python protocols; Mac-only code (MLX, `say`,
notifications) sits behind one, with a portable fallback where one is reasonable.

| Interface | What it does | Implementations |
|---|---|---|
| `AudioSource` (`sources/`) | PCM 16 kHz chunks for one station, and its health | `StreamSource` (ffmpeg), `SdrChannelSource` (a channel of `RtlSdrDevice`'s `rtl_sdr` pipe), `WatchSource` (every channel of a window), `InputSource` (a sound input, through its capture program) |
| Sound inputs (`platform/sound.py`) | the machine's sound inputs, whether it may record, and the program that captures one | Core Audio through miniaudio on a Mac; none elsewhere yet |
| `Segmenter` (`segment/`) | speech into utterances of about 2–20 s | `VadSegmenter` driven by `SileroVad` (ONNX, no torch) |
| `Gate` (`gate/`) | whether an utterance is speech or music | `YamnetGate` (YAMNet on LiteRT, CPU) |
| `Transcriber` (`asr/`) | utterance → text, language, confidence | `ParakeetMlx`, `MlxAudioTranscriber` (Whisper, Qwen3-ASR, Voxtral, Nemotron) |
| The filter (`asr/checks.py`) | drops what can't be speech, flags a line in another language | `check_transcript()` |
| Weak signal (`radio/weak.py`) | flags a broadcast FM line heard through hiss | — |
| `Translator` (`translate/`) | text → text in a target language | `LlmTranslator` (Qwen3.5 through mlx-lm; TranslateGemma opt-in), `MadladTranslator` (CTranslate2, CPU) |
| The reply check (`translate/checks.py`) | keeps only a reply that translates the line: the prompt gives the model one fixed reply for what it can't translate, and a remark about the text is never stored as a translation | `check_reply()` |
| Rules (`rules/`) | source-language text → hits | `KeywordRule` in a `RuleSet`, `LlmRule` read by `LlmRuleChecker`, `SilenceRule`, `TrafficRule` |
| `Actions` (`alerts/actions.py`) | deliver an alert on this machine | `MacActions` (a notification, `say`, a sound, through `platform/mac.py`), `LogOnlyActions` |
| Outputs (`outputs.py`, `mesh.py`) | push events to where the person pointed them | webhooks and live pushes; mesh messages through the `meshtastic` program |
| `Store` (`store.py`) | persistence, search, the speech archive | `Store` (SQLite, FTS5), `AudioArchive` (Opus through ffmpeg) |
| `Asker`, `Digester` (`ask.py`, `digest/digester.py`) | answer a question; pick out what was said | through the LLM queue |
| `Assistant` (`outside/`) | where the LLM jobs run: built in, a model program on this Mac or another computer, or an online service with the person's key | `Assistant` |
| `ModelRegistry` (`registry.py`) | the tracked `models.toml` merged with the person's own entries | `ModelRegistry` |
| `ServiceManager` (`service.py`) | run serve in the background, the system's own way | `LaunchdService` (a LaunchAgent; launchctl through `platform/mac.py`) |

### Sound inputs

A station can hear one of the machine's sound inputs (kind `input`, `sound_input.py`): a radio
plugged in by cable, or one held to the microphone. Everything that depends on the system sits
in `platform/sound.py`, so that a later system adds its own listing there and nothing else
changes:

- **Capture runs in a program of its own** (`python -m wavescribe.platform.capture KEY NAME`,
  run through `programs.Program`), writing 16 kHz mono PCM to its pipe as `rtl_sdr` does. A
  crash, a hang or the system stopping a process that opens a microphone ends only it:
  `InputSource` says why and starts it again. Listing the inputs and asking whether recording
  is allowed stay in the server's process; neither asks the person anything.
- **No name or key is assumed stable.** An input is the key the system gives it and the name
  it shows; a station keeps both and finds its input by the key, else by the name, each time it
  starts, so an input unplugged and plugged back in is found again whatever its key is then.
  While it isn't there the station says so and looks again every 5 seconds, asking the
  system for keys and names alone (`sound.find`): listing how each input is connected is a
  `system_profiler` run on a Mac, too costly to repeat on battery.
- **No single sound server, no desktop session.** Only the Mac is done (Core Audio through
  miniaudio; the microphone permission through AVFoundation). A container has only ALSA's
  `/dev/snd`; a native install has the desktop's sound server (PulseAudio or PipeWire), Bluetooth
  inputs included. Each is a listing and a capture behind the same two functions. A server with
  no session, or no sound server, lists no inputs and starts all the same.
- **A microphone's sound is never kept or played** (`SoundInput.keeps_sound`): the store's
  archive and the page's player refuse it, whatever its kind of radio keeps. Its text goes by
  the station's kind, which the person chooses, as for any station. One input is heard by one
  station.
- **A microphone's words stay on this machine until let out** (`sound_input.stays_here`): it
  hears the room too. The read-time rule for what leaves (`Exports.room`) leaves such a station
  out of every way out (feed, live events, webhooks, pushes, followers, tokens below admin), and
  an alert heard on it and elsewhere too leaves without words and without naming it. Only its
  own admin call (`POST /api/v1/stations/{id}/microphone`) lets it out, kept in the page
  settings with the input it was given for; another input keeps it here again.

Languages are configuration: a station's BCP-47 code picks its speech model (the registry's
chain), its keyword pack, its voice and its translation targets, and LLM prompts name languages
by their CLDR names (`language_name()`). Adding a language is a model and config, never code.

## The edges

**The page** is built from `frontend/` (React, TypeScript, Vite) into `src/wavescribe/web/dist/`,
which is committed and ships in the package, so running Wavescribe needs no Node. The server
serves it with no CDN or web font, and pushes live events to it as Server-Sent Events. It acts
and reads through `/api/v1`, with no token: a request from the machine itself (not through a
proxy, unless it holds the control key) with the `X-Wavescribe` header and a `Host` that names
the machine is given the person's rights there (`table._granted`); from another machine, even
under `--lan`, its controls need a token.

`/api/v1` is the API. The page's own routes, `/api/manage`, are gone; `web/api.py` keeps the
handlers several `/api/v1` routes run. Beside the API, the page has a few addresses of its own
(`parity.OWN`: its state, live events, sound and guides), and a few still read outside
`/api/v1` until later work (`parity.LATER`).

**`/api/v1`** (`web/v1/`, reference [API.md](API.md)) is one route table (`web/v1/table.py`).
Each route is declared once with `route()`: method, path, token scope, name, summary,
parameters, body and answer schemas, an example and its refusal codes. The OpenAPI description
(`docs/openapi.json`, a test keeps it current), the MCP tools and `wavescribe api` are all made
from that table, and a route does what the page does by calling the same function. Each request
in `table._run`:

1. The route is found and the token checked; scopes grant downwards (`admin` ⊃ `control` ⊃
   `read`; `push` apart), and `control` and `admin` come only from this machine unless the token
   says `remote`. A request with no token that passes the page's gate (this machine, no proxy,
   the `X-Wavescribe` header) is the page: `table._granted` gives it admin and everything kept,
   and no token is made. Where the page's reads need no token (`feed.reads_open`), one with no
   token reads along: read scope on the routes of `table.READS`, what may leave this machine.
2. The query and body are checked against the route's schemas; what doesn't fit is a 400
   `bad_request` naming each field.
3. The handler runs. A `Refusal` it raises is 409 with its code, except `not_given`, which is
   403. One audit line is written per request, but none for the page's
   own reads answered (a GET with no `act` and a status under 400).
4. The answer and any refusal go out as the token may be given them. A kind of radio a token
   isn't given is decided by `bandplan.kind_given` (a kind this version doesn't know counts as
   private) and `bandplan.may_tell_where` (`may_tell_range` for a range).
   `web/v1/given.py` holds the helpers the route modules share: stations of such a kind are left
   out of every answer and refusal but the settings' own lists of stations, which are given as
   saved (a hidden station's routes answer 404, and live events go through `event_out`), a
   station to be added is judged by the kind it would be made in (`config.station_kind`),
   frequencies and ranges are told only where allowed, and a level within 15 kHz of such a kind
   (`bandplan.EDGE_HZ`) has no value. The domain applies the same rules through its `kinds=`
   arguments.

What a token isn't given is kept from it in three ways ([API.md](API.md), *What a token sees*):
what was said on such radio is left out for every token but one that reads everything kept, on
this machine (`Call.exports`); stations of such a kind are left out, and what is aimed at such a
frequency is refused; and the instruments' answers leave out such frequencies, places and
levels. The last is a filter on answers: the instruments show the air, so what remains can still
tell roughly where such radio is.

A confirmation (listening to a kind of radio, keeping more, sending out) is its own admin call,
never a side effect of another; a body's `acknowledge` is ignored. The page has no route of its
own beside the API but those `web/v1/parity.py` lists, with why, and a test fails on any other
address the page, its tests or the Mac app name (`tests/web/test_route_literals.py`).

**`/feed/v1` and the outputs** ([FEED.md](FEED.md)) carry one JSON shape per event (`events.py`:
`utterance`, `alert`, `batch`). The feed pulls it; outputs push it to webhooks, and an alert on
its way to an output is kept in the store's `outbox` until it is delivered; a remote station
follows another Wavescribe's feed (`remote.py`) and its lines go through this machine's own
rules. The feed carries text and metadata only; audio stays where it was recorded.

**The CLI** (`cli.py`) builds every command; COMMANDS.md names every command and option, and a
test fails when the two differ. Commands that drive the serve running in the home (`pause`,
`stations`, `alerts mute`…) find it through the home's lock file, which names its page's
address, and send what the page sends; `follow`, `mcp` and `api` talk to a serve over HTTP
with a token. None of them decides anything itself.

### Network use

Running Wavescribe is offline. The network is used only:

- on a click on the page from the machine itself: a model download (a `wavescribe models fetch`
  child), a search of Hugging Face or Radio Browser, checking a stream, and hearing a stream
  before it is kept;
- to what the person configured: the stations' streams, outputs (text and metadata only) and
  the mesh node they named, remote stations;
- by the assistant, when the person chose to run it elsewhere: it gets only lines of kinds of
  radio that may go online (broadcast, and another kind only once turned on and confirmed), and
  checks before each call that this hasn't changed (`outside/gate.py`).

Transcription, translation, search, alerts, the page and Ask built in all work with no network.

## Radio

A receiver is a dongle with its window (a centre and a sample rate). Every consumer of a
receiver reads its one `rtl_sdr` pipe (`sources/sdr.py`, `RtlSdrDevice`): the stations' channels,
demodulated by Wavescribe's numpy and scipy code (`dsp/`: wide FM with RDS, narrow FM and AM with
squelch), watches, the hand tuner (`radio/live.py`) and the ear (`radio/ear.py`). A
`ReceiverSession` (`radio/receiver.py`) watches each open receiver for its waterfall and its
detectors without keeping it on. Scans run `rtl_power` (`radio/scan.py`), which needs the
dongle to itself.

Who may use a receiver is decided in one place each: the keeper (`radio/keeper.py`) makes what
runs match what is kept, moving stations with the receiver that writes them; a scan, a look,
a receiver's check, the hand tuner or the ear holds a receiver through `Keeper.claim`; and
`RadioService.free_for_look` says which receivers a look around may take. A receiver can be lent
(to the ear, or for a look) and goes back when the loan ends.

Every frequency has a kind of radio from the band plan (`radio/bands.toml`, `bandplan.py`):
broadcast, amateur, utility, private or digital, with an unlisted frequency private and a channel
taking the strictest kind its edges reach. Each kind has a policy (how long its text is kept,
whether its sound is, whether it may leave the machine). The person sets them over cautious
defaults, held to what they confirmed: listening to utility and private radio, keeping more
than the default, and sending a kind out are each confirmed once per kind, in one sentence
(`radio/confirmations.py`). The policies in effect are one table, replaced whole on each change,
and the store, the feed, the outputs and the alerts read it when they act. Wavescribe receives
only, and decodes no digital service.

## Alerts

Keyword rules run on the source text on the ASR thread, the moment a line is written down.
Matching (`rules/text.py`) folds case, and accents where a script makes them optional, stems with
Snowball where it has the language, keeps word boundaries, and matches scripts written without
spaces as substrings. A rule names topics from per-language packs, so one rule serves every
language with a pack. LLM rules batch a station's recent speech, behind live translation. The
station watch (`alerts/watch.py`) reads the pipeline's status snapshot every few seconds, the one
the page shows, for a station gone silent or an FM station's RDS starting a traffic
announcement.

Repeats of a rule fold into its open alert as mentions, and an incident ends after the rule's
cooldown with no mention. An alert is delivered by its severity's actions (`[actions]` in
`alerts.toml`); the translations it needs are queued first and waited for a bounded time
(`translation_wait_s`). A translation that fails the language check is discarded, and a spoken
alert without one says its language's fixed phrase, so nothing unchecked is read aloud. Alerts
are stored, rendered as CAP 1.2 for any CAP consumer, and kept in the outbox for each output
until delivered at least once.

## The home and the store

Everything Wavescribe reads and writes, except the Hugging Face cache, is in its home:
`config/`, `data/` and `models/`. The home is `--home`, else `$WAVESCRIBE_HOME`, else the folder
the command started in. `cli.main` makes paths given on the command line absolute, then changes
into the home before anything reads a file or starts a thread, so every module's relative
`config/…` and `data/…` path works and nothing passes the home around. `serve`, `listen`,
`radio tune` and `radio watch` hold an exclusive `flock` on `data/wavescribe.lock`; a second one
on the same home exits with code 3. `serve` writes a ready file (`data/serve.json`) once its page
listens, for programs that start it.

The hand-written `stations.toml` and `alerts.toml` are never rewritten; what the page changes
goes to `config/ui.toml` (`settings.py`), written by the program and laid over them.

The store (`data/wavescribe.db`, `store.py`) is SQLite in WAL mode, so commands can read while
serve writes; searches use a second, read-only connection. Its tables:

- `stations`, `segments` (one per utterance, with the kind of radio it was heard under) and
  `transcripts` with their flags (`weak`, a language check, a re-check);
- `translations`, one per segment and language;
- `transcripts_fts` and `translations_fts`: FTS5 indexes with the `trigram` tokenizer and
  `remove_diacritics`, which need no word boundaries or stemmer, so search works the same in
  every language;
- `alerts`, `alert_mentions` (each line's hit, with spans) and `alert_summaries` (checked
  translations of the quote);
- `deliveries` (each output request, capped) and `outbox` (alerts on their way);
- `catches` (transmissions a watch caught), `marks` (what the detectors saw), `radio_events`
  (what happened on the radio over time) and `achievements`;
- `digests` (every summary made) and `meta` (the version that last wrote the store, and since
  when its rows carry the kind their sender said: noted as this version starts after an
  earlier one).

The schema version is in `PRAGMA user_version`. A store newer than this build is refused and
left untouched (exit code 5). An older one is copied beside itself first, then brought up to
date in one transaction, every step or none.

Text is kept by age alone, 365 days by default: the database file shrinks only some time after
its deletions, so a loop over its size would delete too much. Speech audio is kept by age, 7 days
by default, and capped at 2 GB counted from the sizes stored with it, oldest first. Each kind of
radio has its own times, and all are checked every ten minutes. Speech audio is Opus at 20 kbit/s,
written by an ffmpeg subprocess behind a bounded queue (a full queue skips the audio, never the
text). Music is never stored.

## When things fail

- **A file that can't be read at start** doesn't stop the rest (`damaged.py`). A file a person
  writes is never moved or rewritten: serve starts without what it holds and says which file and
  line. A file Wavescribe writes is set aside as a dated copy and started afresh, on the
  cautious side (no licence, term or confirmation counts as given).
- **A full or missing disk** loses the record, never the alert: a store write that fails raises
  `DiskFull` (or `DiskGone`) inside the store, the pipeline goes on showing what is heard and
  raising alerts, and the page says what isn't being kept.
- **A receiver in trouble** (`unplugged`, `busy`, `stalled`, `failed`) is retried with a pause
  between tries and restarted when it falls silent, its channels kept; the log says a spell of
  trouble when it starts, changes and ends, never at each try. A receiver can be set aside for
  another program, and Wavescribe then never opens it.
- **The clock** (`clock.py`): the wall clock for what people read and what is stored, a
  monotonic clock for timeouts, and elapsed time for real time. Removal by age follows the wall
  clock back at once but forward only as fast as real time passes, so a clock set ahead never
  removes a year of text, and a night asleep is neither a stuck model nor a stale line.

## Decision log

Each rests on evidence: revisit one with evidence, and change its row in the same commit.

| Decision | Why |
|---|---|
| Python 3.12 through uv | the ML wheels (MLX, onnxruntime, LiteRT, CTranslate2) lag new Pythons |
| GPL tools only as separate processes (ffmpeg, `rtl_sdr`, `rtl_power`, `rtl_test`, `meshtastic`); pyrtlsdr is never imported | keeps the code Apache-2.0 |
| Wavescribe's own channelizer, demodulators and RDS decoder (`dsp/`) | a dongle opens in one process at a time, so every channel is cut from its one `rtl_sdr` pipe |
| `rtl_power` for scans | installed with librtlsdr, and fast: the FM band in 3 s, the tuner's whole range in about 30 s |
| Live streams paced to real time in the source | servers send a stream in bursts of 6–20 s; passed on as it comes, the page's player drops most of each burst and utterances share one time |
| An ASR chain per language, Parakeet first for European languages (MODELS.md) | Parakeet is CC-BY-4.0 and about 60× real time on Apple Silicon; Whisper covers about 100 languages |
| Silero VAD, then YAMNet on each utterance, then a hallucination filter | Silero alone treats singing as speech, and a speech model writes plausible text out of noise |
| Alerts on source-language text | translation is the slowest and least reliable stage, so alerts must not wait for it or depend on it |
| Qwen3.5-9B (4-bit, mlx-lm) for translation, alerts and secondary languages, MADLAD-400 as the fallback; never NLLB, SeamlessM4T or Hunyuan-MT | Qwen3.5 measured 2.2× faster than MADLAD and better; the others' licences forbid commercial use or exclude the EU |
| Speak only checked translations, else a fixed phrase | a translator that answers in the wrong language or invents content must never be read aloud |
| No language is picked for the person | a reader must never get a language they didn't ask for |
| A broadcast FM line heard through hiss is flagged `weak`, never dropped, and raises no alert above low | just above the noise the speech model writes plausible wrong words, yet the station may be the only one on the air |
| One announcement per sentence, one alert per incident, confirmed first (`min_mentions`, weak topics, `=` terms) | one sentence can trip several rules, a bulletin repeats its story, and a passing mention is said once |
| Alerts as CAP 1.2, kept in the store's `outbox` until each output has them at least once | the standard alert format; an undelivered alert survives a restart |
| Mesh alerts as direct messages, paced by a floor and a daily cap | a direct message is acknowledged and a channel post isn't; the band is shared, with a duty cycle |
| Overload is shown and shed, never hidden | urgent work keeps running whatever the backlog, and every line says why it has no translation |
| LLM rules batch per station, about every 45 s | one prompt per batch keeps the LLM's share of the GPU small (not measured on a long run) |
| MLX's cache of freed memory held to 1 GB and cleared around every load | on 120 speech clips Parakeet's footprint reached 15.1 GB, against 2.4 GB held (MEASUREMENTS.md) |
| SQLite with FTS5 trigram search, retention by age | no server and no stemmer per language; speech can't come faster than real time, so an age limit is a size limit |
| Page changes in a separate, machine-written `config/ui.toml` | rewriting the hand-edited TOML would drop its comments and layout |
| One home per process, entered at start; one runner per home under a `flock` | relative paths work in any folder, and two runners would share a store and the receivers |
| The network only on a click on this machine, to destinations the person entered, or to where they chose to run the assistant | keeps the offline promise; what may leave is set per kind of radio |
| The feed is text and metadata only | broadcast audio is copyrighted, and text is about a thousand times smaller |
| Kinds of radio from the band plan, enforced in the store, feed, outputs and alerts; the person sets what is kept | laws on radio that isn't broadcast differ by country, and Wavescribe can't know which apply |
| Station lists only from the person's own scans | national registers and community lists mostly forbid redistribution (LICENSING.md) |
| The guides ship in the package, and Wavescribe serves them | once installed, nothing outside the machine is needed |
| The page is React, TypeScript and Vite, and the built page is committed | most contributors know React, and the running machine needs no Node |
| The background service is a per-user LaunchAgent running serve through `caffeinate -i` | it runs in the person's session (notifications, `say`, their model cache) and needs no root |
| `doctor` never opens a receiver and never uses the network | it must be safe to run at any time, offline, beside a running Wavescribe |
| A Hugging Face model counts as installed only when every file is whole; a file of 100 MB or more resumes | the library takes a cut-off file as done, and starts a stopped download over |
| Three clocks, and removal by age that follows the wall clock forward only as fast as real time | a laptop's clock is set by hand, by the network when it returns, or after a flat battery |
| Build the glue, reuse components | no existing project covers this use case |
