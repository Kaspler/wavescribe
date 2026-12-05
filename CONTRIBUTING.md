# Contributing to Wavescribe

Wavescribe is an early alpha and the design is still moving: open an issue before starting large
work. Before changing anything substantial, read
[docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) (how it works, and the decisions already made) and
[docs/LICENSING.md](docs/LICENSING.md) (**check it before adding any dependency or model**).
[docs/RADIO.md](docs/RADIO.md), [docs/MODELS.md](docs/MODELS.md) and [docs/FEED.md](docs/FEED.md)
cover their own areas.

## Getting started

```sh
brew install ffmpeg uv node
uv python install 3.12                      # newer Pythons lack wheels for some ML dependencies
uv sync                                     # includes the dev tools (pytest, ruff, basedpyright)
npm ci --prefix frontend                    # only to change the page
python3 scripts/commit_checks.py install    # the commit checks, as git hooks
python3 scripts/check.py                    # every check CI runs, by name; --quick: the hook's
uv run pytest -m "not models and not slow"  # runs without downloaded models
uv run wavescribe models fetch              # about 8 GB: the tests marked models run too
uv run ruff check . && uv run ruff format --check .
uv run basedpyright
```

With the models fetched, `uv run pytest` runs everything but the Whisper re-check test, which
also needs `uv run wavescribe models fetch whisper-large-v3-turbo`, and the release check below.
A test that needs macOS `say`, ffmpeg or openssl skips without it, and `-rs` says why.

After a clone, `git config blame.ignoreRevsFile .git-blame-ignore-revs` makes `git blame` skip
the two commits that only re-laid out the code.

Before a release, `WAVESCRIBE_NET=1 uv run pytest tests/pipeline/test_stream_net.py` plays a real
http, https and HLS station of the world example list for 10 seconds each through the real ffmpeg
(it needs the network, so it is skipped otherwise).

No radio hardware is needed: internet streams go through the same `AudioSource` interface as
radio, and the radio code is tested on synthetic signals.
A stand-in `rtl_sdr` (`tests/fake_rtl_sdr.py`) plays a made-up sky
(`tests/fake_world.py`: transmitters at fixed frequencies, and a dongle's edges, centre spike and
clock error if asked), and `uv run python tests/page_fixture.py --port 8771` serves the page with
three made-up receivers, from a scratch directory (`--alerts` adds the example alert rules; what
an alert would show, say or play goes into the directory's `actions.log` instead; `--one` serves
one receiver and one antenna instead, saved on two metres with a station there).
`tests/story_fixture.py --story <file> --scene <name>` serves the same stand-ins, scene by
scene, to look at the page on a made-up, repeatable story: the story's clock, its lines fed as if
heard, the local model's answers scripted, and no model loaded (its docstring has the story's
keys). `uv run python tests/page_flows.py` uses the built page end to end on both, in a
headless, muted browser, each on a free port; it needs `npm ci --prefix frontend/flows` and,
once, `npm --prefix frontend/flows run browser` (Playwright's headless Chromium).

The Mac app is built from a clean checkout with `macos/scripts/build-release.sh`. It needs Xcode,
uv, zstd and pkg-config, and downloads seven archives pinned with their SHA-256 and the Python
packages at the hashes in `uv.lock`.
[macos/README.md](macos/README.md) says what each step builds and how to check a release
against your own build. `swift test --package-path macos/Shell` tests the shell's decisions that
need no window (`Sources/ShellLogic`). The shell's Swift follows `macos/Shell/.swift-format`
(lines of 100 at most): `swift format format -i` applies it to the files you pass, and
`swift format lint --strict` checks them.

## Ground rules

1. **Local by default.** Every model runs on this Mac, and there is no telemetry. Another place
   for a model (a program the person already runs, another computer of theirs, an online
   service with their own key) is used only where the person chooses it (docs/MODELS.md, "Run a
   job somewhere else"): nothing goes online until they turn it on, and radio that isn't
   broadcast only after they confirm that kind. Otherwise the network is used only by what the
   person starts: downloads of models and assets, the online searches they make (the station
   directory, Hugging Face's models), the internet stations they add or try, another Wavescribe
   they look up or follow, and the outputs they set up.
2. **Licences are checked before use.** Every direct dependency, tool and model gets a
   [docs/LICENSING.md](docs/LICENSING.md) entry first, following its tiers; a transitive package
   needs one when its licence isn't in tier A. Permissive code can be imported; LGPL libraries
   only dynamically linked, unmodified; GPL tools run only as separate processes. We never
   commit, mirror, convert-and-upload or bundle model weights: users download them from the
   rights holder. Every dependency must be installable offline from a cache. Say which licence
   it has in the pull request.
3. **Nothing private or copyrighted in the repo:** no secrets, personal data, model weights or
   recorded broadcast audio. Test fixtures are synthetic (e.g. TTS-generated) or clearly licensed.
4. **Language-agnostic.** Languages are BCP-47 codes in config. The speech and translation
   models, the keyword pack and the spoken-alert voice are chosen per language from config and
   the model registry, so adding a language takes configuration and a model.
5. **Alerts use source-language text.** Rules read the words as heard, never a translation.
   Translation is for people: delivery waits at most `translation_wait_s` (10 s by default) for
   the alert's translation, then goes out with what it has.
6. **Receive only, on the receivers.** No code transmits with a receiver, and nothing decrypts
   protected services. Alerts leave only through outputs the user sets up (a webhook, ntfy, or a
   mesh node the user owns, which sends them).
7. **Runs 24/7, possibly on battery.** Memory and disk stay bounded, it recovers from SDR or
   stream dropouts, and power draw stays modest. Measure, don't guess.
8. **Platform-specific code sits behind interfaces** (MLX, `say`, notifications), with a portable
   fallback where one is reasonable.

## Code map

`src/wavescribe/` has one module per interface implementation, wired together by `pipeline.py`
and the workers it builds in `workers/` (`queue.py`: the work queue the speech and translation
threads take their jobs from, and the order the LLM's work is taken in):

- **Sources:** `sources/stream.py` (internet streams through ffmpeg), `sources/sdr.py` (an
  `rtl_sdr` pipe) with our numpy/scipy demodulators: `dsp/wfm.py` (broadcast FM),
  `dsp/channel.py` (NFM and AM with squelch), `dsp/rds.py` (RDS); `sources/watch.py` (a
  watch: every channel of a dongle's window at once, each transmission a catch of its own, with
  `dsp/activity.py` noticing them)
- **Radio:** `radio/`, one line per module; the words in italics are the code's own names for
  its parts. [docs/RADIO.md](docs/RADIO.md) says what a person sees of them.
  - Kinds of radio and what is allowed: `bands.toml` and `bandplan.py` (the band plans: what a
    frequency is, how it is demodulated and which kind of radio it is), `kinds.py` (one name
    for each kind, everywhere), `confirmations.py` (what the person confirmed for each kind,
    and each confirmation's sentence), `offers.py` (what may be done with each kind now, as the
    page and the API offer it), `policies.py` (what is kept of each kind and what may leave this
    machine)
  - Finding what is on the air: `scan.py` (a sweep with `rtl_power`, the signals picked out of
    it, FM stations named from their RDS), `catalog.py` (everything heard here, by frequency),
    `stills.py` (pictures of the dial cut from past scans), `scope.py` (the groups of bands a
    person chose to look around in), `look.py` (a *look around*: one pass over them with every
    free receiver), `walk.py` (a *walk*: after a look's quick sweep, its receivers step window
    by window over what it swept, with their detectors on), `found.py` (Found: one row per place
    something was found), `history.py` (Events: what happened on the radio, by band, over
    time), `plan.py` (Stations you can add: which finds the receivers can write, and how)
  - What a signal is: `receiver.py` (a receiver's *session*: its window, waterfall and detector
    while it is on), `marks.py` (*marks*: what the detectors saw at a place, kept across looks),
    `marking.py` (the running app's marks, fed by every session and kept in the store),
    `ladder.py` (the *ladder*: what a signal is, rung by rung, each saying only what its
    evidence allows), `probe.py` (a *probe*: a free receiver listening a few seconds to a find
    so the ladder can say how it sounds and what it is called), `weak.py` (the `weak` flag on
    lines heard through hiss), `rds_changes.py` (what FM stations' RDS said, as it changed)
  - Which receiver does what: `cover.py` (where receivers must sit so a set of channels is
    heard), `writer.py` (which receiver writes each added channel, and what moving one changes),
    `keeper.py` (the *keeper*: added radio stations written by whichever receiver holds them as
    receivers move, the others waiting with their reason), `roles.py` (what a receiver is for:
    looking around, writing stations, or both), `job.py` (work that holds receivers in the
    background: a scan, a look around, a check), `holders.py` (which other program holds a
    dongle, from macOS's USB registry)
  - Hearing by hand: `ear.py` (the *ear*: whatever plays by hand, one at a time, on a receiver
    whose window holds it, or one borrowed for as long as it plays, a *loan*), `live.py` (the
    *hand tuner*: a receiver tuned by hand, heard and never written down, `/api/v1/radio/hand`),
    `hearing.py` (what the ear hears, in words: clear, weak or noise), `views.py` (a receiver's
    waterfall, and a free receiver opened while someone looks at it)
  - Receivers and antennas: `antennas.toml` and `antennas.py` (the kinds of antenna, the ones
    the person has and which receiver each feeds), `reach.py` (how likely each band is with that
    antenna where it stands), `check.py` (Check my setup: one receiver, from its USB cable to
    its antenna), `gain_step.py` (a receiver overloading through its upconverter steps its gain
    down by itself, one step of its tuner's table at a time), `watch.py` (a *watch*: a station
    that listens to every channel in one receiver's window and keeps whatever is said),
    `words.py` (how messages name receivers, never by a whole serial), `achievements.toml` and
    `achievements.py` (a few small firsts)
  - Ways in: `service.py` (the Radio screen's parts in `serve`: scans, the heard list, and a
    frequency made a station), `cli.py` (`wavescribe radio`) and `watch_cli.py` (its `watch`,
    `catches` and `note`)
- **Gate and segmenter:** `segment/vad.py` (Silero VAD), `gate/yamnet.py` (drops music)
- **Speech recognition:** `asr/parakeet.py`, `asr/mlx_audio.py`, `asr/checks.py` (the
  hallucination filter), `asr/recheck.py` (Whisper's second opinion on a line heard in another
  language) and `asr/language.py` (language `auto`)
- **Translation:** `translate/llm.py`, `translate/madlad.py`
- **Rules and alerts:** `rules/` (keyword and LLM rules), `alerts/` (notifications, spoken
  alerts, CAP 1.2 in `cap.py`, `watch.py` for a silent station and traffic announcements,
  `replay.py` behind `alerts replay`)
- **Storage, search and questions:** `store.py` (SQLite with FTS5), `search.py` (how a query
  matches), `ask.py`
- **Digests:** `digest/` (the points the local model picks out of what was said:
  `request.py` what is asked for, `selection.py` what is read, `grounding.py` what is kept of
  the model's reply, `prompts.py` what the model is asked, `answer.py` what a digest says,
  `calls.py` its calls to the model, `digester.py` the line of digests; `schedule.py` the
  `[digest]` schedule, `speech.py` reading one aloud without holding an alert back, `cli.py`
  how a terminal shows one)
- **Outputs and federation:** `outputs.py` (webhooks and pushes), `events.py` (the shared JSON
  shape), `remote.py` (follows another Wavescribe's feed)
- **Other programs and agents:** `agent/` (`client.py` a running Wavescribe from another
  program's side and `wavescribe follow`, `mcp.py` the MCP server, made from the API's
  description, `shapes.py` a digest in the feed's shapes, `cli.py` the `follow`,
  `digest` and `mcp` commands, `home_cli.py` the `pause`, `resume` and `stations` commands,
  which reach the `serve` running in their home), `api_cli.py` (`wavescribe api`: each API
  route as a command, made from the table), `token_cli.py` (`wavescribe token`) with
  `control.py` (the key a command on this machine reaches the page's controls with); see
  [docs/AGENT_TOOLS.md](docs/AGENT_TOOLS.md)
- **The web page:** `frontend/` holds the page's sources (`src/reading/` Read, `src/radio/`
  Radio and My setup, `src/shell/` the frame around the screens, Internet, Earlier and Add as a
  station, `src/manage/` Settings,
  `src/journey/` the first run, `src/help/` Help, `src/terms/` the terms, `src/lib/` and
  `src/components/` what they share, `src/styles/` the design tokens in
  `src/styles/tokens.css`), built into `web/dist/`. `web/`
  holds the server (`server.py`, `feed.py` for `/feed/v1`, `api.py` for the page's controls,
  `v1/` the API for programs: one route table, its schemas and its OpenAPI description);
  `app.py` runs a session and applies page changes, which `settings.py` keeps in
  `config/ui.toml`
- **The home:** `home.py` (the folder with `config/` and `data/`: `--home`, `WAVESCRIBE_HOME`
  or the folder a command starts in, which `cli.main` changes into first; the examples that
  come with Wavescribe; the lock one station runner holds). A command-line option that takes a
  path uses `home.given_path` as its type, so it counts from the folder it was typed in
- **Models and system:** `models.toml` (the model registry, with pinned revisions and licences)
  read by `registry.py`; `catalog/` (station and model catalogues), `admin.py`, `downloads.py`,
  `system.py` (the resource monitor), `mlxmem.py` (the limit on MLX's cache of freed memory, and its counters),
  `doctor.py` (`wavescribe doctor`, the offline self-check),
  `service.py` (`wavescribe service`, the background service on macOS); in `scripts/`,
  `bakeoff.py` (speech models compared on recorded clips)
- **The commands:** `cli.py` builds every command; [docs/COMMANDS.md](docs/COMMANDS.md) lists
  them with their options, and `tests/tooling/test_docs_commands.py` fails when a command or an
  option is missing from it. Its option tables come from each option's `help=` and `metavar=`:
  change those, then `uv run python scripts/commands_doc.py` writes the tables again. A message that tells someone what to run builds the command with
  `invocation.typed()`: `uv run wavescribe …` in a Wavescribe folder, `wavescribe …` where it
  is installed as a package; `tests/tooling/test_invocation.py` fails on a hint that spells it out

## Conventions

Some older code differs: follow these anyway, and leave what you touch closer to them.

### Names and places

- One module per interface implementation (`sources/stream.py`), in a package per area
  (`radio/`, `web/v1/`). Small modules; type hints on public functions.
- A helper two areas need goes in a top-level module named for it (`refusal.py`, the table
  below), not in the first module that used it, nor in a `utils.py`.
- A command lives in its area's `cli.py` (or a `<name>_cli.py` beside it) as an
  `add_parser(sub)` that `cli.py` calls.
- Plain names: `_free_model_memory`, not `_let_go`. A quantity carries its unit: `freq_hz`,
  `wait_s`.
- Config is TOML (only `config/*.example.toml` is tracked); runtime data goes in `data/`.
- Log with `log.event`, timing every pipeline stage.

### Layers and state

- Imports sit at the top. One inside a function is only for an optional heavy dependency (a
  model library) or a module some platforms lack, never to get around a cycle. Older code has
  many imports inside functions, the commands and `app.py` most, and they are counted (see
  *Counted older faults* below); they move to the top as their module is worked on, and new
  code adds none.
- What differs between operating systems goes in `src/wavescribe/platform/`, and nothing else
  asks which system it runs on (`sys.platform`, `os.name`, Python's `platform`). The modules
  only some systems have, or have in part (`resource`, `fcntl`, `select`…), are imported there
  alone, and macOS's own programs (`say`, `ioreg`, `sysctl`, `caffeinate`…) are run from
  `platform/mac.py` alone. The import check refuses all three anywhere else.
- Layers point down: domain types and helpers; store, sources and models; pipeline and radio;
  `app`; web, agent and CLI on top. The import check holds it, for the page's imports too
  (`python3 scripts/check_layers.py`); the older upward imports it lists in
  `scripts/check_layers_allowed.txt` come off the list, and a new one goes on only with its own
  reason (Commit checks, below).
- A function takes what it needs, not the whole `App`; nothing reads another object's `_private`
  field. A request is parsed at the edge: domain code takes typed values, not the request's dict.
- No mutable state at module level: it belongs to an object that is passed in. A table other
  threads read is replaced whole, never changed in place.
- No waiting on a thread and no IO while holding a lock; a field shared between threads names
  the lock that guards it.
- No compatibility code for versions never released.

### Errors and refusals

- What can't be done raises its area's `refusal.Refusal` subclass (`ChangeError`, `RadioError`…)
  with the person's sentence, a snake_case `code` and any fields:
  `raise ChangeError(f"There is no antenna {antenna_id!r}.", "unknown_antenna")`. Callers branch
  on `code`, never on the words.
- New HTTP work goes on `/api/v1`. A route is declared once with `@route` in its area's
  `web/v1/` module, its codes in `refusals=` and docs/API.md. `table.py` answers a `Refusal` 409
  with `{"error": …, "code": …, …fields}`, `NotFound` 404, and an unexpected exception 500 with
  the code `internal` and a plain sentence, its cause logged, never dressed as 400;
  `web/unexpected.py` decides that answer for the router and the server, and for the agent
  tools.
  `Refused(status, code, sentence)` is for what the request gets wrong (400, 401, 403, 413, 429).
- A sentence a person reads gives one plain cause, what is kept, and what to do: "Couldn't
  download the model: the connection dropped. What arrived is kept; download again to go on."
  The raw cause goes to the log only.

### Tests

Each test is one of three kinds:

- **Surface:** drives a way in (HTTP v1, the CLI, the feed, MCP, the page fixture, the
  pipeline's public entry) and asserts on what comes out.
- **Logic:** a pure function with real content: DSP, the band plan, parsing, rules.
- **Promise:** nothing goes online uninvited, no telemetry, licences, `docs/openapi.json`,
  security.

Not wanted: asserting a private field, patching a private name, reading source text, or checking
only an exact English sentence. Assert on codes and fields; a few snapshot tests keep the
wording looked at. Older tests still do the first three, and about half the page's test files
read its source text. Patching or setting a private name and reading the page's source are
counted (see *Counted older faults* below); a new test does none of them, and one that is
changed loses them where it can.

A matrix test (every tuner by every band, every kind of radio by every act) keeps its expected
rows in a text file beside it, one row per line, and a plain run only reads them.
`WAVESCRIBE_REGEN_MATRIX=1` rewrites them from the code (tests/support/matrix.py); use it only
in a commit that changes nothing else, so each row that moves is seen on its own. Rows chosen
by hand, each with its reason beside it, are never rewritten: one that moves is changed by hand.

The page is tested four ways, none of them reading its source: what a `.ts` module exports (an
area's `words.ts`, a module in `lib/`); a hook, mounted by `frontend/tests/mount.mjs`; a
component, drawn once to its markup by `frontend/tests/render.mjs` and read narrowly (an element,
an attribute, a class, the server's own words, never a long stretch of markup); and, for what
needs a click, an effect or a real layout, a browser flow in `frontend/flows/`, run each night.

- A test's name says what holds, in about 70 characters:
  `test_a_stronger_neighbour_station_is_rejected`; on the page,
  `test("a band is called by its everyday name", …)`.
- New tests call `/api/v1`.
- Fakes over mocks: a stand-in for the outside thing (the `rtl_sdr` process, a translator), not
  `unittest.mock`.
- A test doesn't sleep: it waits on a condition or takes a clock it is given. One that can pass
  only in real time is marked `slow`, which the everyday run leaves out and the nightly run
  takes. A marker pyproject.toml doesn't register is refused, and a test still running after
  three minutes stops with every thread's stack.
- **The fast suite** is what CI runs on every push:
  `uv run pytest -m "not models and not slow" -n auto --dist loadfile`. It leaves out the tests
  marked `models`, which need the downloaded models and run on a developer's Mac, and those
  marked `slow`, which run each night (`.github/workflows/nightly.yml`). `-n auto --dist
  loadfile` runs it in parallel, one process per CPU with each test file kept in one. The
  page's tests are `npm --prefix frontend test`.

### Comments

A comment says why, what the code can't show: `# capped: after a day of tries, 2.0 ** 1024
overflows`. Never what the next line does, what the code used to be, or who asked and when.
Commented-out code is deleted.

### Formatting and checks

- Python: `uv run ruff format .` and `uv run ruff check .`. No `# fmt: skip`; `# fmt: off` …
  `# fmt: on` only around an aligned table of numbers, with its reason beside it. Ruff also
  refuses a blind `except Exception`, loose pytest style and a function past a complexity of 20;
  what it found when those rules began is listed file by file in pyproject.toml, and a file
  that moves takes its line with it under its new path. A new one that must stay carries
  `# noqa` with its reason beside it.
- Types: `uv run basedpyright`. The errors it found when it began are listed in
  `.basedpyright/baseline.json`: a new one fails, and one that is fixed leaves the list as it
  runs, so commit the shorter list with the fix.
- The page: Prettier (`npm --prefix frontend run format`) and `npm --prefix frontend run
  typecheck`. ESLint, with React's hook rules and typescript-eslint, is a package of its own:
  `npm ci --prefix frontend/lint`, then `npm --prefix frontend/lint run lint`. CI reports what
  it finds without failing yet.
- The commit checks below run on every commit.

### New code

Older code is counted and only has to get better (*Counted older faults*, below). A line written
now is held at once, at the commit and again in CI, by `python3 scripts/check_new_code.py` on the
lines a change adds (a line it moves from elsewhere isn't new):

- Python: no `Any` (`dict[str, Any]` and `Mapping[str, Any]` for JSON and TOML are fine), no
  `cast()`, no broad or bare `except` that neither raises again nor logs, a new or changed
  function annotates its parameters and its return, no new module-level state (`global`, or a
  lowercase name bound to a new list, dict or set), and no `# type: ignore`,
  `# pyright: ignore` or `# noqa` without its reason after its code. A moved line is new to a
  rule it didn't break where it came from: an `except` whose log stayed behind, or a function's
  local list now at module level.
- The page: no `any` and no `Any` (lib/http.ts's name for it, whose older uses are counted), no
  `as` cast but `as const`, no non-null `!`, and no `@ts-ignore`, `@ts-expect-error` or
  `eslint-disable-next-line` without its reason (after ` -- ` for ESLint).
- The Mac app's shell: no force unwrap, `try!` or `as!` in its sources.
- No waiver for a whole file, whatever its reason: `@ts-nocheck`, `eslint-disable` without
  `-line`, a `# type: ignore` before a module's code, `# pyright:` or `# mypy:` settings, and
  `# ruff: noqa`.
- Sizes, against `scripts/size_baseline.json`, which lists each function over 80 lines and each
  file over 600 as they stood when it was written: a listed function may not grow past its line,
  and a function over 80 lines that isn't listed is new and held; so are a new file over 600
  lines and a file that grows past 800. A file listed over 800 lines may still grow: each commit
  that grows one says by how much, and the file's split brings it down. A file's line from 600
  to 800 only says the file is older, not new: it rises and falls with the file, up to 800.

A function's line in the size list only falls, and so does a file's once its split brings it
under 800: a commit that leaves one above the code it touches is held, and
`python3 scripts/check_new_code.py --write` writes the list as measured. A function or a file
that moves to another file or is renamed takes its line along in the same commit (a function
renamed in its file keeps its length; a rename and a move together are two commits). The list
is raised only in a commit that changes nothing but the lists, to no more than the code
measures, after a merge brought older code in, and it is never removed.

A line that must break a rule ends with a comment that starts with its reason, in words:
`# allowed: <why>` (`// allowed: <why>` in the page and the shell); a code, a ticket number or a
placeholder such as TODO is no reason. Every exception accepted, and every ignore or directive
with its reason, is printed; sizes, annotations and waivers take none. In tests the rules are
counted and printed, not held, except the ignores, the directives, the waivers and the sizes,
which hold; annotations and the shell's force unwraps aren't looked at there. Each message names
the lines, says why the rule holds, how to fix them (the preferred way first) and what is still
fine; the words are in `scripts/new_code_rules.toml`.
The page's rules read it with its own parser, so a commit that changes the page needs
`npm ci --prefix frontend` first.

### One home per job

Some jobs are done in one place, and `scripts/one_home.toml` names each with its home: the page's
requests (`lib/http.ts` and `lib/auth.ts`), the API's routes (`@route` in `web/v1/table.py`, and
`web/api.py`), files written whole (`files.write_atomic`), waits in the parts that keep time
(`clock.pause`), frequency text in the page (`fmtMhz` in `radio/words.ts`), the page's radio
confirmations (`confirmKind` and `takeBack` in `lib/confirmations.ts`), which kind of radio
is the stricter (`stricter_kind` in `radio/bandplan.py`: private radio, though digital comes
after it in the list of kinds), and a program run for what it writes (`Program` in
`programs.py`).
Doing one elsewhere is counted per file, as the older faults are (below): what older code does
is listed, and a file that starts doing it fails with its lines, why, and how to fix it. A
helper that becomes the way to do a job adds its entry in the same commit, with a line that
does the job elsewhere and one that doesn't.

### The page

- React + TypeScript + Vite. The built page is committed with its sources, so running
  Wavescribe never needs Node; the build works offline and bundles every asset.
  `npm --prefix frontend test` runs the page's tests, and `npm --prefix frontend run dev`
  serves the page from its sources as they change, passing `/api`, `/audio` and `/feed` on to a
  running `wavescribe serve` (`WAVESCRIBE_URL`, http://127.0.0.1:8765 by default).
- No `any`, and no alias for it: a payload is typed where it is read.
- A new request goes to /api/v1 through `v1()` in `lib/http.ts`, by the operation's path as
  docs/openapi.json writes it, so its query, body and answer are checked against the API's
  description; on this machine it needs no token. Its types in `lib/api-types.ts` are made by
  `python3 scripts/openapi_types.py`, never edited by hand, and run again when the API changes.
  A refusal is an `ApiError` with `code`, `status` and `data`, and the page branches on `code`;
  one for the terms of use opens their panel by itself.
- New server data is held with `usePoll` (`lib/poll.ts`); what the events stream pushes
  lives in `lib/live.ts`, read with `useTopics` (`lib/store.ts`).
- What an area says lives in its `words.ts` (the reading view's `strings.ts`): pure functions,
  tested without a page. Components don't build sentences. Lists and sizes are said by
  `lib/words.ts` (`andWords`, `sizeText`; disk and download sizes are decimal), and a field the
  server may leave out is read with `lib/guards.ts`.
- A screen titles the tab with `useDocumentTitle` (`lib/title.ts`); one loaded when first
  opened sits in `<Lazy>` (`components/ErrorBoundary.tsx`).
- Components are PascalCase in a file of their name (`FoundList.tsx`), hooks `useThing`, other
  modules camelCase. Shared logic goes in `src/lib/`, shared parts in `src/components/`.
- New CSS takes its colours, spacing, radii and type sizes from `src/styles/tokens.css` where a
  token fits. An area's CSS sits beside it, under the area's class prefix (`rd-` for Radio).

### Portability

- No new OS-specific call in shared code: it goes beside the existing ones, behind an interface
  (ground rule 8).
- No new top-level `import resource`, `fcntl`, `termios` or `pty`, and no new `select()` on a
  pipe (read it in a thread).
- A model backend is chosen by asking it for a trait, never by comparing its name.
- Nothing whose only stop is a signal: give it a stop call, a signal only as the fallback.
- Text files are opened with an explicit `encoding="utf-8"`; paths go through `pathlib`.

### Changes and docs

- Small commits with descriptive messages. A change to an interface or a decision updates its
  doc in the same commit (decisions: ARCHITECTURE.md).
- A change to what a person can do updates, in the same change, its guide, its line in
  [docs/FEATURES.md](docs/FEATURES.md) (the README only when the core list changes), and the API
  and CLI, which can do what the page can (or it says why not). Its security is thought
  through; no test holds that. Tests hold the rest (`web/v1/parity.py`, docs/API.md,
  docs/COMMANDS.md, `DESCRIBED` in `frontend/src/lib/router.ts`).
- A change a person would notice gets its line under Unreleased in [CHANGELOG.md](CHANGELOG.md).

### Where things live

- `src/wavescribe/`: the program ([Code map](#code-map)), with `models.toml`, the model
  registry.
- `tests/`: the tests, in a folder per area: `radio/`, `web/` (the API, the feed, the agent
  tools), `pipeline/` (sources, speech, translation, the store), `setup/` (models, downloads, the
  home, the terms), `alerts/` (rules, digests, outputs), `core/` (the app, settings, files) and
  `tooling/` (the commands, the docs checks, the scripts). `tests/support/` holds the harness, the
  v1 client, the fakes and whatever more than one test file uses, each in a module named for what
  it holds: a test file never imports another (`tests/tooling/test_tests_stand_alone.py`). The
  stand-in programs (`fake_rtl_sdr.py`, `fake_rtl_power.py`, with `fake_world.py`) and the page
  and story fixtures sit at the top of `tests/`.
- `frontend/`: the page's sources. The build goes to `src/wavescribe/web/dist/`, which is
  committed.
- `macos/`: the Mac app's shell and its build scripts ([macos/README.md](macos/README.md)).
- `scripts/`: the commit checks, the layer check and the measuring tools.
- `config/`: the tracked examples (`*.example.toml`, `keywords/*.example.toml`). A real config
  file there is ignored by git.
- `docs/`: the guides for people starting out (GETTING_STARTED, FEATURES, HARDWARE, RADIO,
  TERMS) and for developers (FEED, COMMANDS, MODELS, LICENSING, AGENT_TOOLS, API), then
  ARCHITECTURE, MEASUREMENTS and PYTHON_PACKAGES. `docs/openapi.json` is made from the API's
  route table (`uv run python -m wavescribe.web.v1 > docs/openapi.json`), and a test fails when
  it is out of date.
- **In the package:** the wheel carries the examples in `wavescribe/examples/` and the guides
  `guides.py` lists, with the images they show, in `wavescribe/docs/`. `hatch_build.py` works them
  out as the wheel is built and takes only `*.example.toml` files git tracks, so a real config file
  never goes into a wheel. An installed package reads
  its examples and guides from there, a Wavescribe folder from `config/` and `docs/`
  (`home.packaged`, `guides.locate`). Nothing else in `docs/` is packaged or served.

| Helper | The one place |
| --- | --- |
| Frequency text, to the hertz | `mhz_text(mhz)` in `src/wavescribe/radio/bandplan.py` |
| What a home holds: its config and data folders, the logs, the page's settings, serve's ready file, the lock | `CONFIG_DIR`, `DATA_DIR`, `LOG_DIR`, `SETTINGS_PATH`, `READY_PATH`, `LOCK_PATH` in `src/wavescribe/home.py` (relative: every command runs in its home) |
| A file replaced whole: written beside it, flushed, owner-only unless said, then moved in place | `write_atomic(path, data, *, mode=0o600)` in `src/wavescribe/files.py` |
| Whether a frequency may be listened to as the page or the API asks | `require_listen(freq_hz, mode, region, acknowledge)` in `src/wavescribe/radio/service.py`: refuses with code `bad_mode` or `acknowledge` |
| Waiting longer after failures in a row | `Backoff(first, most)` in `src/wavescribe/retry.py`: `failed()` gives the wait and doubles it, `worked()` starts short again |
| A channel's demodulator, by its mode | `make_demod(rate, offset_hz, mode, *, deemphasis_us, channel_hz, squelch_db)` in `src/wavescribe/dsp/channel.py` |
| Sizes in bytes, and as a person reads them | `GB`, `MB` (decimal: disks and downloads, as Finder counts them), `GIB`, `MIB` (binary: memory) and `size_text(n)` in `src/wavescribe/units.py` |
| Running a program for what it writes (`rtl_sdr`, `rtl_power`, a sound input's capture program): started, its stderr read as it comes, killed and reaped at the end | `Program(command, on_line)` in `src/wavescribe/programs.py`, used as `with … as cap`: `cap.read(timeout_s)`, `cap.said`, `cap.text`; `own=` is given the process as it starts (`radio.holders.own` for a receiver's) |
| Which system this is, and what the person's machine is called in a sentence ("Mac", "computer"); a clock that counts sleep; whether a socket may bind a port's wildcard beside one listening on it | `NAME`, `IS_MAC`, `IS_LINUX`, `MACHINE`, `ELAPSED_CLOCK`, `SHARES_PORTS`, `architecture()`, `processor()`, `macos_version()` in `src/wavescribe/platform/__init__.py` |
| macOS's own programs: a notification, speech, a sound played, the voices installed; a program kept from idle sleep; a password kept in the Keychain | `notify`, `speak`, `speak_until`, `play`, `voices`, `available()`, `kept_awake(command)`, `can_keep_awake()`, `Keychain(tool).find`/`add`/`delete` in `src/wavescribe/platform/mac.py`; `CommandFailed` with what the program said |
| What a system program printed, None if it is missing, fails or hangs; what macOS's tools print about the machine, and the person's own settings there | `output(args, timeout)` in `src/wavescribe/platform/__init__.py`; `vm_stat()`, `sysctl(*names)`, `ioreg(*args)`, `usb_devices()`, `pmset(*args)`, `voice_list()`, `system_profiler(data_type)`, `global_setting(key)` in `src/wavescribe/platform/mac.py`, each with `run=` for another reader |
| Running serve in the background, the system's own way | `service_manager(home)` in `src/wavescribe/service.py`, a `ServiceManager`: `definition(job)`, `loaded()`, `install(job)`, `uninstall()`, `status()`, `installed()`; `LaunchdService` is the one there is |
| This process's CPU time and peak memory; a file lock taken without waiting | `own_usage()`, `lock(fd, *, shared=False)`, `unlock(fd)`, `FILE_LOCKS` in `src/wavescribe/platform/__init__.py` |
| A program's output read from its pipe as it comes, waiting at most a given time | `PipeReader(fd, size).read(timeout_s)` in `src/wavescribe/platform/__init__.py`: b"" at the end, None if nothing came in time |
| Whether a process runs, waiting for it to end; whether a socket has something to read, whether anyone reads a descriptor | `process_alive(pid)`, `wait_exit(pid, poll_s)`, `readable(conn, timeout_s=0)`, `unread(fd)` in `src/wavescribe/platform/__init__.py` |
| Work in the background holding receivers (a scan, a look around, a check) | `Job` in `src/wavescribe/radio/job.py`: `phase`, `running`, `holds(device_id)`, `start_thread`, `wait` |
| Waiting in tests | `wait_for(cond, timeout=10.0)` in `tests/support/wait.py` |
| The app harness in tests | `make_app`, `Running` in `tests/support/app.py` |
| The v1 test client | `call`, `token`, `audited` in `tests/support/v1.py` |
| Stand-ins and fakes in tests | `tests/support/fakes/`; the stand-in programs run by path from `FAKES_DIR` |
| A test request from another machine | `Running.call(…, elsewhere=True)`, or `ElsewhereConnection(server)` for any client, in `tests/support/elsewhere.py`; through a proxy, an `X-Forwarded-For` header (`PROXIED` in `tests/web/test_api_v1.py`) |

## Commit checks

`scripts/commit_checks.py` and the import check run in a `pre-commit` hook
(`python3 scripts/check.py --quick`) once you've run `python3 scripts/commit_checks.py install`
(a `pre-commit` hook of your own is kept, and it says what to add to it). It blocks a commit
when an import points up a layer (*Layers and state*), or when:

- the built page doesn't match the page sources being committed;
- the page's API types (`frontend/src/lib/api-types.ts`) aren't what
  `python3 scripts/openapi_types.py` makes of docs/openapi.json;
- a new dependency, or a new transitive one whose licence isn't in tier A, has no LICENSING.md
  entry; or a model is added or re-pinned without its `license`, `license_url` and `tier` in
  models.toml, or without LICENSING.md updated in the same commit;
- docs/PYTHON_PACKAGES.md doesn't list exactly the packages and versions in `uv.lock`: after
  changing dependencies, run `uv sync --offline`, then
  `uv run --offline python scripts/licence_table.py` (on macOS, where every package installs),
  and stage the page;
- a `wavescribe` command isn't named in docs/FEATURES.md, written as `wavescribe <name>`: every
  command has its line in that list. It is a tripwire for commands only; what the page
  can do has no such check, so add its line by hand;
- a Python file skips ruff's formatter (`# fmt: skip`), or switches it off (`# fmt: off`)
  without a reason beside it;
- a list of older faults takes a new one: an upward import goes on
  `scripts/check_layers_allowed.txt` only with its own reason after ` # ` (`a -> b  # why`),
  and the type errors in `.basedpyright/baseline.json` may not grow in number. A type error
  that must stay is marked where it is, with `# pyright: ignore[<rule>]` and its reason, and
  stays off the list. A file or a code goes on ruff's per-file ignores in pyproject.toml only
  with its own reason on its line; a finding that must stay is marked where it is, with
  `# noqa: <code>` and its reason. A file the commit renames takes its entries with it under
  its new name, with nothing beside them;
- a file breaks one of the counted rules more than `scripts/debt_baseline.json` lists for it,
  or the list is raised, beyond what the commit moves between files, in a commit that changes
  anything else (see below);
- a text file it changes names a sound device by its product (tests and docs use generic
  names such as "Built-in Microphone"), or gives the number of an issue kept elsewhere (a B
  and three digits) where the text should say the thing itself;
- a line it adds breaks a rule for new code, or it makes a function or a file too big
  (*New code*, above).

**Counted older faults.** `python3 scripts/check_debt.py` counts, per file, where older code
breaks the rules above: imports of Wavescribe's own modules inside functions, the page files a
test reads as text, the private names a test patches or sets (the private names tests read are
shown too, not held), the page's `Any`, and each job done outside its one home. It prints the
totals, and CI runs it. A count that rises fails, and so does a file that starts breaking a
rule; a count that falls passes, and `python3 scripts/check_debt.py --update` lowers the list to
match, never raising a line. When a merge brings in older code,
`python3 scripts/check_debt.py --write` writes the list as measured, in a commit that changes
only the lists and raises no line past what the code measures (subject
`debt: baseline after <what landed>`); the list is never removed. Code moved from one file to
another takes its lines along in the same commit (`--write` moves them), as long as nothing
rises overall; a renamed file's line moves to its new name. CI holds every commit of a push to
the same.

Checks of your own can go in `.git/hooks/pre-commit.local`: the hook runs it afterwards when it
exists and is executable. Do what a blocked commit says and commit again; don't bypass the hook.

Every pull request runs the same checks on GitHub, each job its steps of `scripts/check.py`:

- `uv sync --locked`, which fails on a `uv.lock` out of step with pyproject.toml;
- ruff, and the commit checks over everything it brings at once, not commit by commit
  (`commit_checks.py check --base <rev>`);
- the import check;
- ShellCheck over every shell script;
- basedpyright, which fails on a type error `.basedpyright/baseline.json` doesn't list, and on
  a baseline that still lists one that is fixed;
- the tests that need no models and aren't slow, in parallel, each stopped after three minutes,
  with the 50 slowest listed (`TEST_WORKERS: 0` in `.github/workflows/ci.yml` runs them in one
  process);
- the same tests on Linux;
- the page's own tests, Prettier, ESLint (what it finds is shown without failing yet; the step
  fails when its tools don't install, ESLint can't run, or its config reaches no .ts or .tsx
  file of the page), and a fresh build of the page compared with the committed one;
- the rules for new code, over everything the push or pull request adds
  (`check_new_code.py --base <rev>`, in the page's job, where its parser is installed);
- the commands in docs/FEATURES.md;
- the Mac app's shell: its format (swift-format from Xcode 27.1, on GitHub's `xcode-27` runner;
  skipped with a warning on a runner without it), a build as the app build makes it, and
  `swift test` on it.

Each night the tests marked `slow` run on their own (`.github/workflows/nightly.yml`). The same
night the page flows run: the terms and the first run, Settings, the Radio tab and the feed on
the page fixture, and reading, search and a question on the story fixture.

## License

By contributing you agree that your contributions are licensed under [Apache-2.0](LICENSE).
