# Command reference

Every `wavescribe` command and every option it takes, as `--help` prints them. The guides say
what the commands are for: [GETTING_STARTED.md](GETTING_STARTED.md) for stations, alerts and
keeping it running, [RADIO.md](RADIO.md) for receivers, [FEED.md](FEED.md) and
[AGENT_TOOLS.md](AGENT_TOOLS.md) for other programs.

Run a command from the Wavescribe folder, as `uv run wavescribe <command>`. `--help` after any
command prints its options (`uv run wavescribe radio scan --help`), and `wavescribe --version`
the version. The option tables are written from that `--help` by `scripts/commands_doc.py`, and
a test fails when a command or an option is missing here or a table says other than `--help`.

- [`models`](#wavescribe-models): list, download and remove models
- [`serve`](#wavescribe-serve): the page
- [`listen`](#wavescribe-listen): stations in the Terminal
- [What is kept and which models run](#options-for-what-runs): options `serve`, `listen`,
  `radio tune` and `radio watch` share
- [`alerts`](#wavescribe-alerts): the alerts raised, and trying rules and voices
- [`search`](#wavescribe-search) and [`recent`](#wavescribe-recent): what was said
- [`radio`](#wavescribe-radio): receivers
- [`service`](#wavescribe-service) and [`doctor`](#wavescribe-doctor): the background service
  and the self-check
- [`follow`](#wavescribe-follow), [`digest`](#wavescribe-digest), [`mcp`](#wavescribe-mcp),
  [`token`](#wavescribe-token) and [`api`](#wavescribe-api): a running Wavescribe, from the
  Terminal or another program
- [`pause`](#wavescribe-pause), [`resume`](#wavescribe-resume), [`stop`](#wavescribe-stop)
  and [`stations`](#wavescribe-stations): the `serve` running in this home, from the Terminal
- [`jobs`](#wavescribe-jobs): where the assistant runs (the built-in model, a model program,
  or online)
- [`record`](#wavescribe-record): a clip of a station, for comparing speech models
- [Exit codes](#exit-codes)

Only `models fetch` downloads anything. No command goes online by itself: where you chose
another place for the assistant (`jobs`), the commands that use it send it their jobs there,
and `jobs test` sends it one small request.

**The home.** Every command keeps its settings in `config/` and what it keeps in `data/` (and
models that aren't in the Hugging Face cache in `models/`), inside its home: the folder
`--home DIR` names, else the one in `$WAVESCRIBE_HOME`, else the folder it is started in.
`--home` goes before or after the command's name (`wavescribe --home DIR serve` or
`wavescribe serve --home DIR`); a home that doesn't exist yet is made. Paths given on the
command line, and relative paths in the environment, count from the folder the command is
started in; relative paths inside the home's own files count from the home. A home without its
own `config/stations.toml` has no stations until some are added on the page (they are kept in
`config/ui.toml`) or the example stations file is copied there; one without its own
`config/alerts.toml` uses the example alert rules that come with Wavescribe, and a language
with no keyword pack in its `config/keywords/` uses the pack that comes with Wavescribe.
`serve`, `listen`, `radio tune` and `radio watch` run one at a time in a
home: another started on the same home stops at once with exit code 3, saying which process
has it and its page's address. The other commands work beside them.
A command that reads a home's data (`data/wavescribe.db`) brings data an older Wavescribe wrote
up to date, after keeping a copy of it as it was beside it (`data/wavescribe.schema-<N>.db`, N
its format before; without the copy, nothing is changed and it says why). Data a newer
Wavescribe wrote, which this one can't read, stops it at once with exit code 5, naming that
version; nothing in it is changed.

## `wavescribe models`

List, download and remove models ([MODELS.md](MODELS.md), [LICENSING.md](LICENSING.md)).

### `wavescribe models list`

The registered models with their licences and whether each is installed and accepted. One that
was downloaded but isn't whole on disk any more (a file missing or cut short, its download
folder moved or partly deleted) says `not whole`, what is wrong and how to download it again.

| Option | What it does |
|---|---|
| `--json` | one JSON object per line, for scripts and AI agents (experimental) |

### `wavescribe models plan`

Which models suit this Mac for what you want, before any station exists: for each job (speech
per language, translation, summaries and answers), the one recommended, a stronger one where
this Mac has room for it, and the others, each with why, its size, the memory it needs and
whether we tested it. The recommended models fit this Mac together; one that doesn't fit says
why. It downloads nothing: `models fetch` with the ids it names does.

| Option | What it does |
|---|---|
| `--want WANT` | `read` (written down), `translate` (also translated) or `assist` (also summaries and answers); required |
| `--languages LANGS` | the languages spoken, comma-separated BCP-47 tags, or `auto` for detected; required |
| `--into LANGS` | the languages to translate into, from `translate` on |
| `--json` | the plan as one JSON object, as `GET /api/v1/models/plan` gives it (experimental) |

### `wavescribe models fetch`

`models fetch [ID …]` downloads models from their rights holders: the ones named, or with no
id the first model of each chain (about 8 GB).

- It first says how many models and how much there is to download and how much disk is free,
  and refuses when the disk has no room for it. A model that is installed already is skipped
  without using the network.
- In a terminal it shows progress bars. With its output going to a file or a pipe it prints a
  line such as `300 MB of 1.5 GB (20%)` at most every 15 seconds.
- A download that fails (the site couldn't be reached, the download was cut off, a certificate
  this Mac doesn't trust, a full disk, the site having trouble or not offering it, a file that
  isn't the model) ends with one line after `wavescribe:` and exit code 1: the model by its name, one plain
  cause, that nothing is broken and what is kept, and what to do. It never shows the library's
  own text, an address or a checksum; when something unexpected went wrong, a line before it
  says what, for a report. Files that finished are kept, and the same command again
  downloads only what is missing. A file that was cut off continues where it stopped when it is
  a Hugging Face file of 100 MB or more or a model from a URL with a checksum, and the sentence
  says so; any other starts again from its beginning. A part-file nobody has written to for a
  week, or of a revision no longer pinned, is removed, and `models remove` removes a model's.
- Ctrl-C stops it at once, says which models finished and which didn't, and exits with 130.
- Once they are downloaded, models named by id switch back on the jobs they do that were
  switched off in the first run ([`setup decline`](#wavescribe-setup-decline)): a translation
  model translation, and one that also writes summaries and alerts described in your words
  those too. It goes through the `serve` running in this home, else into the home's settings;
  where that fails, a line names each job that may still be off and the `setup decline JOB
  --undo` that switches it back on. A fetch with no id switches nothing back on.
- When everything named is installed it writes `data/THIRD_PARTY_MODELS.md` and ends with the
  command that starts Wavescribe.

Certificates are checked against the operating system's trust store. The registered models
are public: no Hugging Face account or token is needed.

| Option | What it does |
|---|---|
| `--accept-license LICENCE` | accept an opt-in or restricted model's licence, by the licence id `models list` shows |
| `--non-commercial` | acknowledge that a restricted model is for non-commercial use only |

### `wavescribe models accept`

`models accept ID --license LICENCE` accepts the licence of an opt-in or restricted model
whose weights are already on disk.

| Option | What it does |
|---|---|
| `--license LICENCE` | the licence id, as `models list` shows it (required) |
| `--non-commercial` | acknowledge that a restricted model is for non-commercial use only |

### `wavescribe models credits`

Prints the attribution for the installed models, as Markdown. No options of its own.

### `wavescribe models recheck`

Says whether Whisper listens again to lines heard in another language than their station's
([MODELS.md](MODELS.md#speech-recognition-chain-default-order)), and which downloaded Whisper
does it; `models recheck off` switches it off and `models recheck on` back on, from the next
such line. It talks to the `serve` running in this home, which keeps the choice in
`config/ui.toml`, and says so when none runs there.

| Option | What it does |
|---|---|
| `on`, `off` | switch it (without: only say how it stands) |
| `--json` | one line: `on`, `model`, `waiting`, `replaced`, `kept`, `skipped` |

### `wavescribe models remove`

`models remove ID [ID …]` deletes what those models put on this disk, and `models remove --all`
every model that is installed. It lists each model with the space it frees and where it is,
asks before deleting anything, and ends with how much it freed.

- A model from Hugging Face goes from the library's cache (`~/.cache/huggingface/hub`, or where
  `HF_HUB_CACHE` or `HF_HOME` puts it), through the library's own cache code: only the
  repository and revision Wavescribe downloaded, and of that revision only Wavescribe's files
  when another program added others. The weights sit in a store the whole cache shares, and a
  file there is deleted only when nothing else in the cache uses it; the listing says how much
  stays for that reason. The part-file of a download that stopped goes too.
- A model from a URL goes with its folder in `models/`, and with any download of it that didn't
  finish.
- A model of your own at a path you gave (`local:` in `config/models.local.toml`) is never
  removed.
- A model with nothing on this disk is refused, and then nothing is removed.
- Any answer but `y` to the question removes nothing, with exit code 1.
- While `wavescribe serve` runs in the same home, the removal goes through it: a model that a
  running station or the loaded translator uses right now is refused with the stations' names,
  and nothing is removed; the others go, and its stations stop planning to use them. While
  `wavescribe listen` runs in the same home, nothing is removed: stop it first.

Stations that need a removed model have no text until it is downloaded again (`models fetch`,
or Settings → Languages). Licences you accepted stay accepted.

| Option | What it does |
|---|---|
| `--all` | every model that is installed, instead of naming them |
| `-y`, `--yes` | don't ask before removing |

## `wavescribe serve`

`serve [STATION …]` runs Wavescribe and its page, at <http://localhost:8765>. Stations named
here start right away; with none, the ones that ran last time do. A new home has no stations:
`serve` runs all the same, and its page asks what you want to hear. It also takes
[the options for what runs](#options-for-what-runs).

| Option | What it does |
|---|---|
| `--config FILE` | the stations file (default `config/stations.toml`; a home without one has only the stations added on the page) |
| `--host ADDRESS` | the address to listen on (default `127.0.0.1`: this machine only). Another machine that reaches it reads only, as with `--lan` |
| `--lan` | listen on every address, so other devices on the network read along (read-only); `--host` is then ignored |
| `--port PORT` | the page's port (default 8765). Another program listening on it, on any address, stops `serve` at once with exit code 4. `auto` takes the first port of 8765 to 8784 that nothing listens on, `auto:N` of N to N+19, and after those one the system picks; the port taken is in the startup line, never saved |
| `--behind-proxy` | a reverse proxy or tunnel forwards to this server: every request counts as another machine's (read-only, feed tokens required) |
| `--public-read` | through a proxy, let anyone read the page (what was said, alerts, audio) without a feed token |
| `--allow-remote-ask` | let other machines ask the local model questions (it is busy meanwhile) |
| `--open` | open the page in the default browser |
| `--ready-file PATH` | where to write the ready file (default `data/serve.json` in the home): written once the page listens, removed when `serve` stops ([FEED.md](FEED.md#starting-wavescribe-from-another-program)) |
| `--parent-pid PID` | follow that process: when it ends, `serve` stops as with SIGTERM, with exit code 0; if it has ended already, `serve` doesn't start |
| `--settings FILE` | where the page keeps its changes (default `config/ui.toml`) |

Who can read and do what with each of these is in [FEED.md](FEED.md) and
[SECURITY.md](../SECURITY.md).

## `wavescribe listen`

`listen STATION [STATION …]` writes stations down in the Terminal, without the page: one line
per utterance (`[time] station language text`), its translations underneath, the words that
tripped a rule marked, and a `!!` line for each alert announced. What is said is stored and
checked for alerts as under `serve`, except that rules in plain language (`kind = "llm"`) and
`verify` need `serve`. It sends nothing to webhooks, pushes or a mesh node: those need `serve`
too. Its stations are the stations file's and those added on the page. A
station that is only listened to, or that another Wavescribe transcribes, is refused: there is
no text to print. With no station at all, it says how to add one and exits with code 2. It also
takes [the options for what runs](#options-for-what-runs).

| Option | What it does |
|---|---|
| `--config FILE` | the stations file (default `config/stations.toml`; a home without one has only the stations added on the page) |
| `--duration SECONDS` | stop after this long (default: until Ctrl-C) |
| `--source SOURCE` | hear one station from somewhere else: a stream address, an audio file, or a receiver as `sdr:SERIAL/MHZ[?gain=20&center=MHZ]`. One station only. A file or a stream given for a radio station keeps its kind of radio, and so what is kept of it, but isn't stored as heard on a receiver |
| `--realtime` | with a file as `--source`: play it at its own pace, not as fast as it reads |

**A receiver as `--source`** is `sdr:SERIAL/MHZ`, with options after a `?`, joined by `&`:
`sdr:00001234/99.0?gain=20&ppm=1`.

| Option | What it does |
|---|---|
| `gain` | tuner gain in dB (default 20; through an upconverter, below 28.8 MHz, the band's figure where that is lower, unless a gain is given) |
| `ppm` | the dongle's crystal error in parts per million (default 0) |
| `center` | where the dongle tunes, in MHz (default: a little below the station, 0.3 MHz for broadcast FM and 0.25 MHz otherwise, since every dongle has a spike at its centre) |
| `rate` | samples per second (default 2400000) |
| `deemphasis` | broadcast FM's time constant in µs: 50 (the default) or 75, as in the Americas |
| `mode` | `wfm` (broadcast FM), `nfm` or `am` (default: what the band plan says for the frequency) |
| `channel` | the channel's width in kHz for `nfm` and `am`, 2.5 to 30 (default: the band plan's) |
| `squelch` | a fixed squelch level in dBFS (default: automatic) |
| `ack` | `ack=1` confirms that you may listen to this radio where you are, as `--acknowledge` does for `radio tune` ([RADIO.md](RADIO.md#the-law-where-you-are)) |

## Options for what runs

`serve`, `listen`, `radio tune` and `radio watch` take these too.

| Option | What it does |
|---|---|
| `--no-translate` | transcribe only |
| `--asr MODEL` | the speech model's id, for every station (default: the first in the chain that covers the station's language) |
| `--translator MODEL` | the translation model's id |
| `--no-gate` | transcribe songs too: no speech/music gate |
| `--no-store` | keep nothing in `data/wavescribe.db`: no search, no questions, no alert history, and under `serve` an alert that hasn't reached its webhook is lost at a restart |
| `--audio-days DAYS` | keep speech audio this many days (default 7), or `never`: speech audio is not recorded, and the page can't switch recording on until Wavescribe starts without it. `0` is refused, so that a number never means something else: say `never` |
| `--audio-max-gb GB` | the cap on the speech audio kept, in GB as Finder counts them (default 2) |
| `--text-days DAYS` | keep text and translations this many days (default 365), or `keep`: no age limit. `0` is refused: say `keep`. About 11 GB a year for four talk stations |
| `--alerts FILE` | the alert rules file (default `config/alerts.toml`, else the example) |
| `--no-alerts` | no alerts: no rule runs |
| `-v`, `--verbose` | log pipeline events to the Terminal |

Under `serve`, what Settings → **Storage and privacy** has saved replaces the three limits.
They are for broadcast radio and internet stations; other radio keeps what its class says
([RADIO.md](RADIO.md#what-wavescribe-does-with-each-kind-of-radio)).

## `wavescribe alerts`

The alerts raised, and ways to try rules and voices
([GETTING_STARTED.md](GETTING_STARTED.md#7-get-alerts)). `alerts` alone is `alerts list`.

| Option | What it does |
|---|---|
| `--json` | one JSON object per line, for scripts and AI agents (experimental; [AGENT_TOOLS.md](AGENT_TOOLS.md)) |
| `--config FILE` | the stations file that `--json` and `cap` take station names from (default: the one `serve` reads; a station not in it goes by the name it was stored with) |

### `wavescribe alerts list`

The latest alerts, oldest first: number, when, severity, rule, stations, whether it was
delivered, and what was said, with `(+2)` for further mentions. Takes `--json` and `--config`
as above.

| Option | What it does |
|---|---|
| `--limit N` | at most this many (default 20) |

### `wavescribe alerts cap`

`alerts cap ID` prints one alert as a CAP 1.2 (Common Alerting Protocol) XML document, for
programs that take CAP. `ID` is the alert's number, as `alerts list` shows it (`#12` is `12`).
No options of its own: it names the alert's stations as the feed does, from the stations file
`alerts --config FILE cap ID` gives (default: the one `serve` reads).

### `wavescribe alerts check`

`alerts check "SENTENCE"` says which word rules a sentence would trigger, at what severity and
with which actions; nothing is raised. Exit code 1 when no rule matches. It also says when the
rules file has a key it doesn't take, and when topic rules have no word list in that language.

| Option | What it does |
|---|---|
| `--language TAG` | the sentence's language, as BCP-47 (`es-ES`); required |
| `--alerts FILE` | the alert rules file (default `config/alerts.toml`, else the example) |
| `--settings FILE` | where the page keeps its rules and changes (default `config/ui.toml`) |

### `wavescribe alerts replay`

Runs everything stored through the rules and says what would have been announced: how many
alerts at each severity, per day, and per rule with its commonest words. For trying a draft
before using it.

| Option | What it does |
|---|---|
| `--alerts FILE` | the rules to try (default `config/alerts.toml`, else the example) |
| `--settings FILE` | where the page keeps its rules and changes (default `config/ui.toml`) |
| `--hours HOURS` | only the last hours (default: everything stored) |
| `--examples N` | also show the last N announcements |

### `wavescribe alerts rules`

Lists the rules of the `serve` running in this home, each with its kind, severity and state:
`on`, `off` (switched off), `muted until 21:30` or `muted until unmuted`. `--json` prints one
rule per line.

### `wavescribe alerts mute`

Mutes a rule for a while: `alerts mute water --for hour`, `--for tomorrow` (until 07:00 the next
morning) or `--for until-unmuted`. Its alerts are still made and listed, marked muted, and none
of them is announced or sent meanwhile; the mute lasts through a restart and ends by itself.
It talks to the `serve` running in this home; `--json` prints the rule as it is after.

### `wavescribe alerts unmute`

Switches a muted rule back on: `alerts unmute water`. Its next alert is announced as usual. It
talks to the `serve` running in this home; `--json` prints the rule as it is after.

### `wavescribe alerts test`

Sends a test notification and speaks each voice's fixed phrase, naming the voices that
aren't installed. While Wavescribe runs on this Mac, the notification goes through it and is
shown the way its alerts are: by the program that started it where that program shows them,
and not at all while they are turned off there (it says so). With none running, the command
posts it itself.
Where notifications can't be shown (no `osascript`), it says the test was only written to the
log.

| Option | What it does |
|---|---|
| `--language TAG` | only this voice's language |
| `--alerts FILE` | the alert rules file (default `config/alerts.toml`, else the example) |
| `--settings FILE` | where the page keeps its voices and changes (default `config/ui.toml`) |

## `wavescribe search`

`search WORDS` searches everything kept, originals and translations, oldest match first. A word
matches at the start of a word (`*word`: anywhere in one); words in double quotes are a phrase,
quoted again for the shell: `'"boil water"'`. Exit code 1 with no match.

| Option | What it does |
|---|---|
| `--station ID` | only this station |
| `--limit N` | at most this many (default 30) |
| `--json` | one JSON object per line, for scripts and AI agents (experimental; [AGENT_TOOLS.md](AGENT_TOOLS.md)) |
| `--config FILE` | the stations file that `--json` names stations from (default: the one `serve` reads; a station not in it goes by the name it was stored with) |

## `wavescribe recent`

The last lines written down, newest last: one line per utterance (`[time] station language
text`), its translations underneath. It reads what is kept in `data/wavescribe.db`, as `search`
does, so it works whether Wavescribe runs or not, and it has every station kept on this machine.
Exit code 1 when there is nothing to print.

| Option | What it does |
|---|---|
| `--station ID …` | only these stations (their ids); `--station a b` is `--station a --station b` |
| `--limit N` | at most this many, the latest (default 20) |
| `--since TIME` | only lines heard since this time: a time of day like `21:30` (yesterday's when it is still to come), or seconds since 1970 |
| `--json` | one JSON object per line, oldest first, for scripts and AI agents (experimental; [AGENT_TOOLS.md](AGENT_TOOLS.md)) |
| `--config FILE` | the stations file that `--json` names stations from (default: the one `serve` reads; a station not in it goes by the name it was stored with) |

## `wavescribe radio`

Receivers: scan bands, see what was heard, tune a frequency, watch a band
([RADIO.md](RADIO.md)). `RECEIVER` is a receiver's id from the stations file (`a`) or a
dongle's serial. A command that opens a receiver is refused while another program has it
open, a running Wavescribe included; the message says where the page does the same.

These options mean the same wherever a `radio` command takes them:

| Option | What it does |
|---|---|
| `--config FILE` | the stations file (default `config/stations.toml`; a home without one has only the stations added on the page) |
| `--region REGION` | the band plan's region: `cept` (Europe), `1`, `2`, `3` (the ITU regions) or `jp` (default: `[radio] region` in the stations file, else from this machine's locale) |
| `--gain DB` | tuner gain in dB, above 0 (default: the receiver's own, 30 for a dongle named by its serial; through an upconverter, below 28.8 MHz, the band's figure where that is lower) |
| `--ppm PPM` | the dongle's crystal error in parts per million (default: the receiver's own; for a dongle named by its serial, 0) |

### `wavescribe radio bands`

The band plan for your region: what is where, how it is demodulated and its privacy class.
Takes `--config` and `--region`.

### `wavescribe radio scan`

`radio scan RECEIVER [RANGE]` finds signals. `RANGE` is a band's id from `radio bands`
(default `fm`), `START:STOP` in MHz, or `all`. Takes `--gain`, `--ppm`, `--config` and
`--region`.

| Option | What it does |
|---|---|
| `--no-rds` | don't listen for FM stations' names |
| `--rds-seconds SECONDS` | the longest it listens for names at each stretch of FM it tunes (default 12) |
| `--min-snr DB` | how far above the noise a signal must be to count (default 8) |
| `--watch MINUTES` | sweep again and again for this long, to catch radio that talks now and then (walkie-talkies, aircraft, amateurs) |

### `wavescribe radio spurs`

`radio spurs RECEIVER [RANGE]` lists the receiver's own signals (spurs), which scans then
mark. `RANGE` is where to look (default `all`). Takes `--gain`, `--ppm`, `--config` and
`--region`.

| Option | What it does |
|---|---|
| `--learn` | sweep now, with the antenna disconnected, and keep what shows up |
| `--forget` | forget the spurs learnt for this receiver |

### `wavescribe radio heard`

Everything scans have found here and kept. Private radio is listed only while you keep its text:
by default it is never written ([RADIO.md](RADIO.md#what-is-found-of-private-radio)).

| Option | What it does |
|---|---|
| `--config FILE` | the stations file (default `config/stations.toml`; a home without one has only the stations added on the page) |
| `--json` | one JSON object per line (experimental) |

### `wavescribe radio rds`

`radio rds RECEIVER MHZ` prints one FM station's RDS as it arrives: name, programme type,
radiotext. Takes `--gain`, `--ppm`, `--config` and `--region`.

| Option | What it does |
|---|---|
| `--seconds SECONDS` | how long to listen (default 30) |

### `wavescribe radio tune`

`radio tune RECEIVER MHZ` listens to one frequency and prints what is said, as `listen` does
for a station; nothing is saved as a station. It takes `--gain`, `--ppm`, `--config`,
`--region` and [the options for what runs](#options-for-what-runs).

| Option | What it does |
|---|---|
| `--language TAG` | what is spoken, as BCP-47 (`es-ES`) |
| `--translate TAG …` | translate into these languages |
| `--mode MODE` | `wfm`, `nfm` or `am` (default: the band plan's) |
| `--squelch DBFS` | a fixed squelch level in dBFS (default: automatic) |
| `--acknowledge` | confirm that you may listen to this kind of radio where you are; aircraft, ship and private radio ask for it once, and it is kept for the kind ([RADIO.md](RADIO.md#what-wavescribe-asks-you-once-per-kind)) |
| `--duration SECONDS` | stop after this long (default: until Ctrl-C) |

### `wavescribe radio hear`

`radio hear MHZ` hears a frequency in the Wavescribe running in this home, as **Hear it** on
Radio does, by the same rules: on a receiver that holds it, else on one borrowed for it, which
goes back when listening stops ([RADIO.md](RADIO.md#listening-by-hand)). Its sound plays on the
page; nothing plays here. It prints where it plays and, for a borrowed receiver, what it paused.

| Option | What it does |
|---|---|
| `--receiver ID` | only this receiver |
| `--mode MODE` | `wfm`, `nfm` or `am` (default: the band plan's) |
| `--squelch LEVEL` | `open` (hiss and all), `auto`, or a fixed level in dBFS such as -40 (default: the band's: open on medium wave, shortwave broadcasting, single-sideband and digital bands, else auto) |
| `--take` | take a receiver even if that stops what it runs, until listening stops |
| `--stop-look` | end a look around or scan that has the only receiver that can hear it |
| `--acknowledge` | confirm that you may listen to this kind of radio where you are, as for `radio tune` |
| `--keep` | keep the lent receiver where it went, as a move of yours |
| `--stop` | stop hearing; a lent receiver goes back |
| `--json` | the answer, as JSON |

### `wavescribe radio move`

`radio move RECEIVER MHZ` moves a receiver in the Wavescribe running in this home, as the page
does. With `--look` it is lent there to be looked at instead, its saved centre untouched, by the
rules of `radio hear` ([RADIO.md](RADIO.md#listening-by-hand)).

| Option | What it does |
|---|---|
| `--look` | lend it there to be looked at; what it runs pauses until it is sent back |
| `--take` | with `--look`: pause what it runs meanwhile, without being asked |
| `--stop-look` | end a look around or scan that has it first |
| `--force` | move it although stations pinned to it stop |
| `--back` | send a lent receiver back; what it paused starts again |
| `--keep` | keep a lent receiver where it went, as a move |
| `--json` | the answer, as JSON |

### `wavescribe radio look`

`radio look` starts a look around in the Wavescribe running in this home, as Radio's **Look
around** does: with every free receiver set to look around, or only those named
([RADIO.md](RADIO.md)). Radio shows it as it goes.

| Option | What it does |
|---|---|
| `--receiver ID` | only this receiver, whatever its role; give it again for more |
| `--no-names` | don't read FM stations' names |
| `--walk` | then walk the receivers over what was swept, window by window |
| `--stop` | stop the look around |
| `--json` | the answer, as JSON |

### `wavescribe radio moment`

`radio moment MHZ` asks the Wavescribe running in this home to listen to a signal for a moment
([RADIO.md](RADIO.md#listening-for-a-moment)): a receiver whose window takes it in, on already
and free or writing stations, listens to it at its next chance, with no retune. It waits for
that, a minute at most, and prints what it heard: speech, music or neither, and with speech the
offer, "Sounds like French. Add it as a station in French?" where a speech model that tells
languages apart is loaded already, else "Speech heard. Which language is spoken?". The ask goes
on for two minutes at home, so one not heard within the minute may still be heard after. Nothing
is added, and no words or sound are kept; what it heard is kept with the find, as a probe's is.
Adding it stays yours, on Radio or with `stations`. Exit code 1 when it wasn't heard, or was
refused: single sideband, digital radio, a kind not confirmed for listening (the find's own,
with the `wavescribe radio confirm` that gives it), listening paused, no receiver there, or
none free, each said with its way out.

| Option | What it does |
|---|---|
| `--json` | what it heard, as JSON |

### `wavescribe radio take`

`radio take` says whether hearing asks before it takes a receiver from what it runs;
`radio take always` stops asking, `radio take ask` asks again (`radio.ear.take`).

### `wavescribe radio watch`

`radio watch RECEIVER WINDOW` watches every channel of a band at once and writes down whatever
is said on any of them (experimental). `WINDOW` is a band's id or `START:STOP` in MHz, about
2.25 MHz at most. It takes `--gain`, `--ppm`, `--config`, `--region` and
[the options for what runs](#options-for-what-runs).

| Option | What it does |
|---|---|
| `--language TAG` | what is spoken, as BCP-47, or `auto` (the default): each utterance in its own language |
| `--languages TAG …` | with `auto`: the languages it may be (`de en`) |
| `--translate TAG …` | translate into these languages |
| `--mode MODE` | `nfm` or `am` (default: the band plan's) |
| `--threshold DB` | how far over a channel's noise floor counts as a transmission (default 8) |
| `--acknowledge` | confirm that you may listen to this kind of radio where you are, kept for the kind ([RADIO.md](RADIO.md#what-wavescribe-asks-you-once-per-kind)) |
| `--minutes MINUTES` | stop after this long (default, or 0: until Ctrl-C) |

### `wavescribe radio catches`

What watches caught and kept, with what was said.

| Option | What it does |
|---|---|
| `--mhz MHZ` | one channel only |
| `--width KHZ` | with `--mhz`: this many kHz either side of it as well |
| `--hours HOURS` | this far back (default 24; 0: everything) |
| `--limit N` | at most this many (default 100, up to 500) |
| `--json` | one JSON object per line (experimental) |

### `wavescribe radio events`

What happened on the radio, by band: when your stations were on the air, receivers' troubles
and overloads, each step down of a receiver's gain (with the gain it went down to), what was
seen on open radio, catches and alerts
([RADIO.md](RADIO.md#what-happened-on-the-radio)). It reads this machine's store, so private
radio, which a running `serve` shows from memory only, isn't there unless you keep its text. Takes
`--config` and `--region`.

| Option | What it does |
|---|---|
| `--hours HOURS` | this far back (default 24; at most 168, a week) |
| `--json` | one JSON object per line, oldest first (experimental) |

### `wavescribe radio set-aside`

`radio set-aside RECEIVER` sets a receiver aside for another program in the Wavescribe running in
this home: it lets the receiver go, doesn't open it until it is used again (a restart
included), and another receiver writes its stations where one hears them
([RADIO.md](RADIO.md#setting-a-receiver-aside)). From this machine only, as moving a receiver
is. `RECEIVER` is its id, as the Radio tab names it (`a`).

| Option | What it does |
|---|---|
| `--off` | use it again: Wavescribe may open it, and its stations come back to it |
| `--json` | the server's answer, as one line of JSON: `receiver` (as the Radio tab lists it, with `state` `set_aside` or null) and `stopped` (what was ended there: `station`, `watch`, `look`, `hear`, `live`, `monitor`, `scan`) |

It exits 1 with the server's reason when it is refused (no such receiver) or no Wavescribe runs
in this home.

### `wavescribe radio confirm`

`radio confirm KIND ACT` confirms, in the Wavescribe running in this home, one of what it asks
once per kind of radio, and prints the sentence you confirm
([RADIO.md](RADIO.md#what-wavescribe-asks-you-once-per-kind)). `KIND` is `amateur`, `utility`,
`private` or `digital`; `ACT` is `listen` (utility and private), `keep-more` or `send-out`. It
is recorded as given from the command line.

| Option | What it does |
|---|---|
| `--withdraw` | take it back, and say what that stops or removes (the sentence Settings shows beside it). Taking back `keep-more` removes what it kept, within a minute (its words past the default days, all its sound), so it says that first and asks once |
| `-y`, `--yes` | with `--withdraw`: don't ask before taking back `keep-more` |
| `--json` | the server's answer, as one line of JSON: `kinds` (each with `name`, `acts`, `says`, `taking_back` and `taking_back_count`), `waiting`, and `given`, or `withdrawn`, `stopped`, `taking_back` and `count`; the question before taking back `keep-more` goes to the error output |

Taken back, it prints `Taken back: "<the sentence>"`, for `listen` what that stopped, and then
what taking it back does, the sentence Settings showed beside it. Before taking back `keep-more`
it prints what that would remove and asks `Take it back? [y/N]`, both on the error output so
`--json` keeps its one line; anything but yes, or nobody to answer (the input ends), takes
nothing back: it says "Nothing was taken back." and exits 1. In a script, add `--yes`.

It exits 1 with the server's reason when it is refused (a kind that doesn't ask that, or one the
stations file confirms, which only the file takes back) or no Wavescribe runs in this home.

### `wavescribe radio kept`

`radio kept` says what the Wavescribe running in this home keeps of each kind of radio, as
Settings' *What's kept* shows it: how long its words are kept, its sound, and whether it may
leave this Mac. With a `KIND` (`amateur`, `utility`, `private` or `digital`) and a change, it
changes that kind, as the page does. For digital radio, which gives no words, the days are how
long the frequency and time of each find are kept (`--days never`: not written at all).

| Option | What it does |
|---|---|
| `--days DAYS` | how many days its words are kept (more than 0), `keep`: as long as the general retention keeps text, or `never`: none kept, shown live only. `0` is refused, so that a number never means something else: say `never` |
| `--sound`, `--no-sound` | keep its speech audio too, or not (digital radio has none: refused) |
| `--leaves`, `--no-leaves` | let it leave this Mac (the feed, webhooks, followers), or not |
| `--json` | what is kept of each kind, as one line of JSON: per kind `line`, `found_line` (how long the frequency and time of its finds are kept), `days` (a number, `"keep"` or `"never"`), `sound` and `leaves` |

Keeping a kind's words longer than its default (radio amateurs' never wait), or its sound, or
letting a kind leave, waits for its confirmation: it exits 1
and names the `wavescribe radio confirm` that gives it. It also exits 1 with the server's reason
when no Wavescribe runs in this home.

### `wavescribe radio plan`

`radio plan` says which stations you can add from here, from the Wavescribe running in this home: what
the last look around found, the plan for your receivers (which receiver moves where to write
what), what doesn't fit and why, and what else your receivers and this Mac could carry
([RADIO.md](RADIO.md#stations-you-can-add-from-here)). Its last line is the command that adds
the plan's finds.

| Option | What it does |
|---|---|
| `--all` | from everything heard, not only the last look around |
| `--finds IDS` | the plan for these finds (ids, comma-separated) instead of the proposal, or `none` for nothing chosen; nothing changes |
| `--add IDS` | add these finds as stations (ids, comma-separated, as the plan names them): their receivers move |
| `--language FIND=LANGUAGE` | with `--add`: the language spoken on a find, as BCP-47 (default: the one you said is on the air at the first run, else told apart by itself); repeat for each |
| `--acknowledge KIND` | with `--add`: confirm you may listen to this kind of radio (`utility`, `private`) where you are, kept for the kind ([RADIO.md](RADIO.md#what-wavescribe-asks-you-once-per-kind)); repeat for each |
| `--json` | the server's answer, as one line of JSON |

`--keep IDS`, the earlier name of `--add`, still works. With `--add` it exits 1 when nothing was
added. It exits 1 with the server's reason when it is
refused (listening paused, a look around running, a find not heard here) or no Wavescribe runs in
this home.
### `wavescribe radio role`

`radio role RECEIVER ROLE` says what a receiver is for, in the Wavescribe running in this home:
`look` (looking around), `stations` (writing stations), `both`, or `default` to go back to the
default ([RADIO.md](RADIO.md#what-each-receiver-is-for)). A preference: a look around prefers
receivers set to look, and nothing is stopped or retuned.

| Option | What it does |
|---|---|
| `--json` | the server's answer, as one line of JSON: `id`, `role`, `role_default`, `role_when_default` (the role its default is), `colour_order` |

### `wavescribe radio found`

`radio found` lists everything found and the places you saved by hand, newest first, in the
Wavescribe running in this home: each place's frequency, band, what was learnt about it (speech,
a name, …) and whether it is on the air, quiet, or not seen since a time
([RADIO.md](RADIO.md#found)). Saved is not listened to: nothing here writes, watches or tunes.
It exits 1 with the server's reason when it is refused, or when no Wavescribe runs in this home.

| Option | What it does |
|---|---|
| `--band BAND` | one band only, by id (`fm`, `2m`, …) |
| `--limit N` | how many to list (200 if left out); it says how many there are in all |
| `--json` | the server's answer, as one line of JSON: `found` (each with `id`, `freq_hz`, `band`, `words`, `state`, `saved`, …), `total`, `offset`, `limit` |

### `wavescribe radio found list`

The same as `radio found` alone. Takes [`--band`, `--limit` and `--json`](#wavescribe-radio-found).

### `wavescribe radio found save`

`radio found save MHZ` saves a place to look at later: it is listed in Found, marked as yours,
whether or not anything was found there. Takes `--json`
([as `radio found`](#wavescribe-radio-found)).

| Option | What it does |
|---|---|
| `--name NAME` | a name of your own for it |
| `--note TEXT` | a note: what you hope to find there |

### `wavescribe radio found forget`

`radio found forget PLACE` forgets a place, given as its MHz or its id: its mark until it is on
the air again, what the scans found there, and that you saved it (its name and note stay as a
note, as [`radio note`](#wavescribe-radio-note) keeps them). Takes `--json`
([as `radio found`](#wavescribe-radio-found)).

### `wavescribe radio found check`

`radio found check PLACE …` looks again at these places, and only there, with any receiver free
for it, and says it started. Takes `--json` ([as `radio found`](#wavescribe-radio-found)).

| Option | What it does |
|---|---|
| `--receiver ID` | with this receiver; again for more |

### `wavescribe radio note`

`radio note MHZ` names a frequency, notes something about it or tags it. Takes `--config` and
`--region`.

| Option | What it does |
|---|---|
| `--name NAME` | what to call it (also its name in `radio heard`) |
| `--note TEXT` | anything worth remembering about it |
| `--tag TAG …` | tags, such as `family hiking` |
| `--clear` | forget what was noted for it |

## `wavescribe service`

Runs `serve` in the background on macOS
([GETTING_STARTED.md](GETTING_STARTED.md#11-keep-it-running)). Stopped with
[`wavescribe stop`](#wavescribe-stop), it exits with code 0 and stays stopped until the next
login, or until `service install`: the service starts it again only when it ends with another
code, as after a crash.

### `wavescribe service install`

Starts `serve` now and at every login, restarted after a crash, and keeps the Mac from idle
sleep while it runs. It takes [`serve`'s options](#wavescribe-serve) and
[the options for what runs](#options-for-what-runs), and runs `serve` with them in this home:
the LaunchAgent's file names the home, absolute, as its working folder and as
`WAVESCRIBE_HOME`. Run it again to change them, from the Wavescribe folder or with the same
`--home`. Another `serve` running with this home stops the install, as a taken port does.
It needs a fixed `--port` and no `--parent-pid`. Run this way it has no window for the Mac's
question about the microphone: a station on a sound input records nothing until the question
is answered, and says so: run Wavescribe from the Mac app rather than as a service, and answer
the question there. Whether an answer given in the app lets the service record hasn't been
checked on a real Mac yet.

| Option | What it does |
|---|---|
| `--dry-run` | print the LaunchAgent's file without installing it |

### `wavescribe service uninstall`

Stops the background service and removes it. No options of its own.

### `wavescribe service status`

Whether it is installed and running, its pid, its last exit and where its logs are. Exit code
0 when it runs and 3 when it doesn't (not installed, or stopped).

| Option | What it does |
|---|---|
| `--json` | one JSON object per line, for scripts and AI agents (experimental) |

## `wavescribe doctor`

Checks tools, Python, models, receivers, disk, configuration, the page's port, voices and the
background service, and says what to fix. It works offline and opens no receiver, unless
`--receiver` asks it to check one. It takes
[`serve`'s options](#wavescribe-serve) and
[the options for what runs](#options-for-what-runs), to check what `serve` with them needs;
with none, it checks the options of the installed background service when it runs in this
home. It names the home as an absolute path, first in its text and as `folder` in the summary
line of `--json`. Exit code 1 when something is broken.

| Option | What it does |
|---|---|
| `--receiver ID` | also check this receiver's setup ([RADIO.md](RADIO.md#checking-a-receivers-setup)), from its USB cable to its antenna (repeat it, or `all`). It opens the receiver for about 15 seconds: the `serve` running in this home does it, pausing that receiver's stations and starting them again; with none running, doctor opens it itself |
| `--json` | one JSON object per line, for scripts and AI agents (experimental) |

## `wavescribe follow`

Prints the live feed of a running Wavescribe, one JSON object per line, until interrupted
(experimental; [AGENT_TOOLS.md](AGENT_TOOLS.md)).

| Option | What it does |
|---|---|
| `--url URL` | the running `wavescribe serve` (default: the one running in this home, at the address its page has; else `http://localhost:8765`) |
| `--token TOKEN` | a feed token, which another machine needs once tokens exist (default: `$WAVESCRIBE_TOKEN`) |
| `--stations IDS` | only these stations, comma-separated |
| `--langs LANGS` | only these translations, comma-separated |
| `--alerts-only` | alerts, no utterances |
| `--rds` | also each change in what the FM stations send about themselves (RDS: name, traffic announcement, radiotext), as lines of `type` `rds` |
| `--since-id ID` | first, the utterances after this point (up to 1,000): the `resume` of the last line handled, or what `follow` says when stopped, like `195,197`. An utterance's plain id can miss a line that was still being translated then |
| `--since EPOCH` | first, the utterances heard since this time, in seconds since 1970 (up to 1,000) |
| `--resume FILE` | keep the resume point in `FILE` after each line printed, and start from it: a restart, even after a kill, loses no line (one may come twice); `--since-id` and `--since` count only while the file holds none |

## `wavescribe digest`

A few points on what some stations said while you weren't listening, picked by the running
Wavescribe's local model (experimental;
[GETTING_STARTED.md](GETTING_STARTED.md#6-search-and-ask)).

| Option | What it does |
|---|---|
| `--url URL` | the running `wavescribe serve` (default: the one running in this home, at the address its page has; else `http://localhost:8765`) |
| `--token TOKEN` | a feed token, which another machine needs once tokens exist (default: `$WAVESCRIBE_TOKEN`) |
| `--stations IDS` | only these stations, comma-separated |
| `--minutes MINUTES` | how far back to look (default 60; with `--now`, 5) |
| `--since TIME` | from this time on: a time of day like `21:30`, or seconds since 1970 |
| `--until TIME` | up to this time rather than now (not with `--now`): a time of day like `15:00` (yesterday's when it is still to come), or seconds since 1970; `--minutes` then counts back from it |
| `--language LANG` | write it in this language, as BCP-47 (default: the language chosen for this Wavescribe; while none is, it's needed, and the command says so) |
| `--now` | what one station is on about now: the one `--stations` names, else the station heard last |
| `--speak` | also read its points aloud on the Wavescribe machine, in the alerts' voice for the language; an alert stops it at once |
| `--json` | the server's answer, as one line of JSON |

## `wavescribe mcp`

A Model Context Protocol server on stdin and stdout, for an AI agent, in front of a running
Wavescribe's API for programs (experimental; [AGENT_TOOLS.md](AGENT_TOOLS.md)). Its tools are
the API's operations the token may use; the token's scope is what the agent may do. Without a
token it doesn't start (exit 5) and says how to make one; with no Wavescribe answering, exit 3.

| Option | What it does |
|---|---|
| `--url URL` | the running `wavescribe serve` (default: the one running in this home, at the address its page has; else `http://localhost:8765`) |
| `--token-file FILE` | the file holding the API token (default: `$WAVESCRIBE_TOKEN_FILE`); `wavescribe token make --out FILE` writes one |
| `--tags TAGS` | also offer these groups of operations as tools of their own, comma-separated (e.g. `radio,alerts`), or `all`; by default the common ones, and the rest through `list_operations` and `call_operation` |

## `wavescribe pause`

Pauses all listening in the `serve` that runs in this home, as Pause on the page does: every
station and receiver stops, the models stay loaded, and the page, search and Ask go on
([FEED.md](FEED.md#starting-wavescribe-from-another-program)). It says since when, and how many
stations it stopped; pausing again changes nothing. It finds that `serve` through its home (the
current folder, `--home` or `WAVESCRIBE_HOME`, as every command): with none running there, or
one that doesn't answer, it says so and exits with code 1.

| Option | What it does |
|---|---|
| `--json` | the server's answer, as one line of JSON: `{"paused": true, "since": 1777882502.1}` |

## `wavescribe resume`

Starts again what [`pause`](#wavescribe-pause) stopped, with the changes made meanwhile, and says
how many stations run. Resuming when not paused changes nothing. It finds the `serve` as `pause`
does.

| Option | What it does |
|---|---|
| `--json` | the server's answer, as one line of JSON: `{"paused": false, "since": null}` |

## `wavescribe stop`

Stops the `serve` that runs in this home, as Ctrl-C stops it: every station, receiver and
download stops, and what it keeps is closed. It asks over the page's address
([`POST /api/v1/stop`](API.md#routes)), with no signal, so it also stops the one the Mac app
or the background service started; they leave it stopped (the service starts it again at the
next login, or with `service install`). It waits until that `serve` has stopped, up to 30
seconds, and says so. It finds the `serve` as [`pause`](#wavescribe-pause) does.

| Option | What it does |
|---|---|
| `--json` | the server's answer, once it has stopped, as one line of JSON: `{"stopping": true}` |

## `wavescribe stations`

The stations of the `serve` that runs in this home, adding some as the page does (they are
kept with the page's changes, in `config/ui.toml`), and translating what one said afterwards. It finds the `serve` as
[`pause`](#wavescribe-pause) does. `stations` alone is `stations list`.

| Option | What it does |
|---|---|
| `--json` | one JSON object per station, as `/feed/v1/stations` gives it ([FEED.md](FEED.md#pull-feedv1)) |

### `wavescribe stations list`

Each station's id (what other commands take), name, language and whether it is running or off;
when listening is paused it says so. Takes `--json` as above.

### `wavescribe stations add`

`stations add --url URL --name NAME --language TAG` adds an internet station by its stream's
address, and starts it. An address ending in `.m3u8` is heard as an HLS playlist. The station's
id comes from its name, and the line it prints says it. What the server refuses, such as a name
another station has (ignoring case), is said in the server's words, with exit code 1; so is why
a station added didn't start.

`stations add --list NAME` adds every station of a list that comes with Wavescribe,
`stations.NAME.example.toml` (the home's `config/` first): `world` is news in eight languages,
`ch` stations from Switzerland in German and French, `es` from Spain, `pt` from Portugal. Each keeps the list's `[defaults]` under its own values. A station
whose id is here already is skipped, and it says which were added and which skipped. A list's
stations are only added, unless `--start`.

`stations add --input NAME --language TAG` adds a radio heard through one of this computer's
sound inputs, by the name [`inputs list`](#wavescribe-inputs) shows: a cable from the radio's
headphone socket into a USB sound card or a line in, or the radio held to the microphone. It
is added whether or not the input is plugged in; unplugged, it says so and starts by itself
once it is back. Whether it is a cable or the microphone is guessed from the input, the
microphone when unsure (only an input named Line In or Line Input is a cable unsaid, and a
station taken as a microphone that way says so as it is added, with the
[`stations via`](#wavescribe-stations-via) command that says it is a cable), and `--via` says
otherwise: a microphone's sound is never kept or played, only its words. `--kind`
is the kind of radio it hears (broadcast unless given); one that asks a confirmation first, as
private radio does, is refused until it is confirmed, by its own command, which the refusal
names. One input is one station: a second station on it is refused. With no `--name`, it is
called by what it is (Microphone, Radio by cable), never by the input's name, which stays on
this computer.

| Option | What it does |
|---|---|
| `--url URL` | the stream's address, `http://` or `https://` |
| `--name NAME` | what to call it |
| `--language TAG` | what it speaks, as BCP-47 (`es-ES`), or `auto` |
| `--list NAME` | add every station of a list that comes with Wavescribe instead, `stations.NAME.example.toml` (`world`: news in eight languages), skipping those already here (not with `--url`, `--name` or `--language`) |
| `--translate TAG …` | translate into these languages, or `none` for their own words only (default: the languages chosen for this Wavescribe; a list whose stations name none, as `world`, asks for `--translate` while none is chosen, exit code 2, and with `--json` prints `{"error", "code": "no_language"}`) |
| `--mode MODE` | `listen` (listen only: no text, no model needed), `transcribe`, or `translate` (transcribe and translate; the default) |
| `--start`, `--no-start` | start it now, or only add it (default: a station named with `--url` or `--input` starts, a list's stations are only added). With a list, `--start` also starts its stations that were here already |
| `--input NAME` | a radio heard through this computer's sound input NAME, as `inputs list` shows it (with `--language`; not with `--url` or `--list`); with no `--name`, called by what it is: Microphone, Radio by cable |
| `--via {cable,microphone}` | with `--input`: whether it is a cable from the radio or the microphone (default: a cable only for a line input, else the microphone, which is said; a microphone's sound is never kept or played, and its words stay on this computer until let out) |
| `--kind {broadcast,amateur,utility,private,digital}` | with `--input`: the kind of radio it hears (default: broadcast). One that asks a confirmation first, as private radio does, is refused until it is given, and the refusal says how |
| `--json` | one JSON object per station added, as `stations list --json` gives it; what was skipped or refused goes to stderr |

### `wavescribe stations kind`

`stations kind ID KIND` corrects the kind of radio a station on a sound input hears. What was
kept keeps the kind it was kept as, and what leaves goes by the stricter of that and the new
one. A kind that asks a confirmation first is refused until it is given, and the refusal names
the command that gives it. A station of any other source says its kind can't be changed here,
with exit code 1.

| Option | What it does |
|---|---|
| `--json` | the station as it is now, as one line of JSON |

### `wavescribe stations via`

`stations via ID cable` says a station on a sound input hears a cable from the radio, as when
it was taken as a microphone for being unsure: its sound is kept, and its words go where its
kind of radio's go. `stations via ID microphone` says it is the microphone, which also undoes
an admin's `stations microphone ID cable` or `out`: its sound is no longer kept, and its words
stay on this computer until let out. An input that
sounds like a microphone (by its name, or as the computer's own input but its Line In, or a
Bluetooth one) counts as a cable only by
[`stations microphone ID cable`](#wavescribe-stations-microphone), an admin's command: here it
is refused, with exit code 1, as is a station not on a sound input.

| Option | What it does |
|---|---|
| `--json` | the station as it is now, as one line of JSON |

### `wavescribe stations microphone`

`stations microphone ID out` lets what a station on a microphone writes down leave this
computer, as its kind of radio's does; `stations microphone ID here` keeps it here again, as it
is until `out` is given. The microphone hears the room too, and letting it out says so. A
station given another input stays here again. A station not heard through a microphone is
refused, with exit code 1, as is this command run against Wavescribe on another computer: it is
an admin's, on the computer the microphone is on. `stations microphone ID cable` counts an input that sounds like a
microphone (by its name, or as the computer's own input but its Line In, or a Bluetooth one)
as a cable: its sound is kept and its words go where its kind of radio's go. Only this command
does that: `--via cable` on such an input is refused. Where the stations file says the station
is a microphone, the file wins and `cable` is refused too: say `via = "cable"` there.

| Option | What it does |
|---|---|
| `--json` | the server's answer as one line of JSON: `{"station": …, "warning": …}` |

### `wavescribe stations translate`

`stations translate ID` translates the station's stored lines that have no translation into its
languages, now: lines written down while its translation was paused because the Mac was busy,
before a translation model was there, or while the station wasn't translated. It waits behind
what is being said, one line at a time, so live translation never waits for it, and it waits
while any station's translation is paused. It says how far it got as it goes (on stderr), and
what it did at the end; Ctrl-C stops it after the line under way. Those lines keep the flag
`translated:<language>:later` ([FEED.md](FEED.md)). Lines the model couldn't translate before for
what they said (it declined, or wrote a remark) aren't asked again, and a line heard in the last
few minutes is left to live translation. With nothing to translate, or no translation model, it
says so in the server's words, with exit code 1; so does a request that was stopped or failed.
It finds the `serve` as [`pause`](#wavescribe-pause) does.

| Option | What it does |
|---|---|
| `--hours H` | the lines heard in the last H hours (default: 24) |
| `--limit N` | at most N lines, the newest first (default and most: 500) |
| `--json` | the request as it ended, as one line of JSON, as `GET /api/v1/translate-later` gives it ([API.md](API.md#routes)) |

## `wavescribe inputs`

This computer's sound inputs, for a station heard through one (`stations add --input`). It finds
the `serve` as [`pause`](#wavescribe-pause) does. `inputs` alone is `inputs list`.

### `wavescribe inputs list`

Each input's id (what `inputs test` takes), its name, whether it is a microphone or a cable (a
guess: a cable only for an input named Line In or Line Input, the microphone otherwise), who
may count it as a cable (`line`: it is one; `yours`: unsure, so `--via cable` as it is added,
or `stations via` after; `admin`: it sounds like a microphone, so only `stations microphone ID
cable`) and the station that hears it. Nothing asks the person anything: when the computer doesn't let it
record, it says so.

| Option | What it does |
|---|---|
| `--json` | the server's answer as one line of JSON: `{"inputs": [...], "recording": "allowed"}` |

### `wavescribe inputs test`

`inputs test ID` listens to the input for 10 seconds and says how loud it is: nothing coming in,
very quiet, good, or too loud. Then it writes down what was said, in the language of the station
on that input or the one `--language` gives (`Heard: …`); when nothing was understood, no
speech model for that language is ready, the model is busy or no language is known, it says so
and what to do. Nothing it heard is kept, the words included; a second test while one runs is
refused, as is a test while listening is paused (resume first), with exit code 1. On a Mac the first recording makes the
Mac ask whether Wavescribe may use the microphone: until that is answered, and after a no, it
says so and what to do, with exit code 1.

| Option | What it does |
|---|---|
| `--language TAG` | the language it speaks, as BCP-47 (default: the language of the station on it) |
| `--json` | the server's answer as one line of JSON, as `POST /api/v1/inputs/{id}/test` gives it; a refusal goes to stderr |

## `wavescribe setup`

The first run from the Terminal, as the page runs it, so a Mac without a screen is set up the
same way ([GETTING_STARTED.md](GETTING_STARTED.md#the-first-run)). Each action talks to the
`serve` running in this home and finds it as [`pause`](#wavescribe-pause) does. `setup` alone
is `setup status`. Each takes `--json`: the server's answer as JSON. The terms of use have their
own command, [`terms`](#wavescribe-terms).

| Option | What it does |
|---|---|
| `--json` | the server's answer, as JSON |

### `wavescribe setup status`

The journey's steps with what is done, skipped or to do, the goals chosen, the country, and the
next step. The first step is the terms of use, done only by accepting them.

| Option | What it does |
|---|---|
| `--json` | the journey as `GET /api/v1/setup` gives it |

### `wavescribe setup goals`

The goals offered, those chosen marked; `setup goals fm_radio translate` chooses those (several
allowed, `none` for none). They decide which steps show, which downloads are recommended and
the screen that opens first.

| Option | What it does |
|---|---|
| `--json` | the journey, with each goal's `chosen` |

### `wavescribe setup where`

The country chosen and its band plan; `setup where NZ` chooses a country by its two-letter code,
which also chooses the band plan's region, and says how many finds the new plan puts in a kind
whose finds aren't kept, as the Radio tab does. Nothing detects it: this Mac's time zone and its
region setting may each suggest one, the time zone's first, said as suggestions and never
applied.

| Option | What it does |
|---|---|
| `--clear` | forget the country chosen (the band plan's region stays) |
| `--json` | where you are, as `GET /api/v1/setup/where` gives it, without the list of countries |

### `wavescribe setup languages`

The languages spoken on the radio, those you read in, and this Mac's preferred languages as a
suggestion of order, never chosen.

| Option | What it does |
|---|---|
| `--on-air TAG …` | the languages on the air, as BCP-47 tags; `detect` when you don't know yet (the speech model that tells languages apart is planned, and choosing them later is faster and more accurate); `none` takes the answer back |
| `--into TAG …` | the languages to read it in, as Settings → Languages chooses them, or `none` for the original words only |
| `--json` | the languages, as `GET /api/v1/setup/languages` gives them |

### `wavescribe setup decline`

Switches a job off knowingly ("not now"): `translation`, `rules_in_words` (alerts described in
your words) or `summaries`. `setup ready` then says it is switched off by you and what it would
need, and its models are left out of the downloads; `--undo` wants it again. Choosing where
the assistant runs ([`jobs set`](#wavescribe-jobs-set), the page, `POST /api/v1/jobs/assistant`)
also wants `rules_in_words` and `summaries` again, and downloading a model wants again the
jobs that model does: [`models fetch`](#wavescribe-models-fetch) naming it, the page, or
`POST /api/v1/models/{id}/fetch`. The speech models can't be declined.

| Option | What it does |
|---|---|
| `--undo` | want the job again |
| `--json` | the journey after, with `declined` |

### `wavescribe setup receivers`

Each receiver set up: plugged in or not, free or what holds it, its antenna and where it is,
and its role (with "(default)" while you haven't chosen); then the dongles plugged in but not
set up. Change a role with [`radio role`](#wavescribe-radio-role).

| Option | What it does |
|---|---|
| `--json` | one line per receiver, as `GET /api/v1/setup/receivers` gives them |

### `wavescribe setup kinds`

Each kind of radio in plain words, its rule where you are (open, asks you once before you first
listen to it, can't be read), whether listening to it is confirmed, and the general note on it.
It confirms nothing: `wavescribe radio confirm` or the Radio tab does.

| Option | What it does |
|---|---|
| `--json` | one line per kind of radio |

### `wavescribe setup ready`

Whether each goal you chose works on this Mac with no internet ("ready", "needs a receiver",
"needs 1.2 GB more: …"), the first download that makes something work, and every download in
order. A time is said only while a download measures its speed. It reports only on the goals
chosen: with none, it prints one line that names `setup goals`.

| Option | What it does |
|---|---|
| `--json` | the answer of `GET /api/v1/setup/ready` |

### `wavescribe setup download`

Downloads what the goals need, one after another in the order `setup ready` gives (the speech
detector and the music filter together first), while the `serve` goes on. A model whose licence
needs accepting is refused and skipped: accept it with
[`models accept`](#wavescribe-models-accept) first.

| Option | What it does |
|---|---|
| `MODEL …` | only these models |
| `--stop` | stop the downloads; what they kept stays for the next |
| `--json` | the queue: `state`, `batches`, `current`, `done`, `failed`, `refused` |

### `wavescribe setup step`

Marks one step `done` or `skipped`, or `todo` to do it again: `setup step where done`. The terms
are no step to mark.

| Option | What it does |
|---|---|
| `--json` | the journey after |

### `wavescribe setup skip`

Skips every step left; nothing else changes, so the defaults stay. It accepts nothing.

| Option | What it does |
|---|---|
| `--json` | the journey after |

### `wavescribe setup restart`

Every step to do again; the choices (goals, country, languages) stay.

| Option | What it does |
|---|---|
| `--json` | the journey after |

## `wavescribe terms`

Prints the terms of use ([TERMS.md](TERMS.md)), with their version and whether that version is
accepted; where an older version was accepted, it also says what changed, as the page does.
Until they are accepted nothing receives, downloads, processes or sends, and before any version
was accepted nothing goes online either (the station directory online, the model hub, a
stream's or a playlist's address, another Wavescribe): a command that would asks first in a
terminal ("Have you read the terms of use, and do you accept them? [y/N]", after what changed,
where an older version was accepted, and the three lines the page shows), and with no terminal
to ask in it stops and says what to do.
`WAVESCRIBE_ACCEPT_TERMS=1` in the environment accepts the current version for an unattended
install, recorded as such. Open whatever stays on this Mac: `serve`, the page, the guides,
`doctor`, the station directory as last saved here, and the settings.

| Option | What it does |
|---|---|
| `--json` | the text and its state, as `GET /api/v1/terms` gives them |

### `wavescribe terms accept`

Records that you accept the version you read, as the page's tick box and button do. It goes
through the `serve` running in this home (whose waiting stations then start), or, with none
running, into this home's `config/ui.toml`, so an install can accept before its first start. A
changed text asks again; stations that are already running keep running, and a restart resumes
them. It never accepts by itself, and skipping the first run accepts nothing.

| Option | What it does |
|---|---|
| `--version N` | the version you read, as `wavescribe terms` prints it; any other is refused |
| `--json` | the state after, as JSON |

## `wavescribe token`

Makes, lists and revokes the tokens other machines and programs use: to read the feed
([FEED.md](FEED.md#who-can-read-what)), and for the API ([API.md](API.md#tokens)). Run it on the Wavescribe machine, with the home Wavescribe
runs with (its folder, or the same `--home`), while it runs.

| Option | What it does |
|---|---|
| `--url URL` | the running `wavescribe serve` on this machine (default: the one running in this home, at the address its page has; else `http://localhost:8765`); `make`, `list` and `revoke` take it too |

### `wavescribe token make`

Makes a token and prints it once. Takes `--url`. Without `--scope` it makes the least a token
can be: `read`. Making an `admin` token says what it may do.

| Option | What it does |
|---|---|
| `--label TEXT` | what it is for, shown in the list (at most 60 characters) |
| `--scope SCOPE` | `read` (read the feed and the API; the default), `push` (send events here), `control` (also start, stop and change stations through the API) or `admin` (also confirm a kind of radio through the API); give it again for more ([API.md](API.md#tokens)) |
| `--all-kept` | on this machine, the token reads everything kept, radio that stays here included, as the page does; elsewhere it reads only what may leave, as any token |
| `--remote` | a `control` or `admin` token may also be used from other machines (without it, only from this one, and never through a proxy) |
| `--out FILE` | write the token to `FILE`, readable by you only (mode 0600), instead of printing it |

### `wavescribe token list`

The tokens made, with their ids, scopes (and `all_kept` or `remote` where chosen) and labels,
without their secrets. Takes `--url`.

### `wavescribe token revoke`

`token revoke ID` revokes a token now, by the id `token list` shows; its streams end. A push
token's stations are freed: they go on taking events from any push token, which never change
their class ([FEED.md](FEED.md#many-places-one-central-server)). Takes `--url`.

## `wavescribe api`

Every route of the API for programs ([API.md](API.md)) as a command, made from the API's own
route table, so the command line can do all the API can, with a token and the same scopes,
refusals and limits. It asks the `serve` running in this home, or the one at `--url`.

```sh
uv run wavescribe token make --scope control --out ~/.wavescribe.token
export WAVESCRIBE_TOKEN_FILE=~/.wavescribe.token
uv run wavescribe api                                  # the operations, by group, with their scope
uv run wavescribe api list-stations
uv run wavescribe api stop-station news
uv run wavescribe api add-station --name Talk --stream https://example.org/talk.mp3 --language fr
uv run wavescribe api search --q water --json
uv run wavescribe api follow-events --events utterance,alert   # one JSON line per event
uv run wavescribe api add-station --help              # what one takes
```

An operation is the route's name (`operationId` in [openapi.json](openapi.json)) with dashes.
The parts of its path are arguments, its query parameters and its body's fields are options
(`--translate-to fr de`; a yes-or-no field is `--field` or `--no-field`; a field that holds a list
of objects or an object takes JSON), and `--body JSON` (or `--body -` for stdin) gives the whole
body, which the options then change. The answer is printed as indented JSON; a refusal's
sentence goes to stderr, and so does an answer's `warning` (what the page would say beside it,
such as `add-receiver` with a serial another dongle on USB has too), after the answer, with exit
code 0.

| Option | What it does |
|---|---|
| `--url URL` | the Wavescribe to ask (default: the one running in this home); goes before the operation |
| `--token-file FILE` | the file that holds the token (default: `$WAVESCRIBE_TOKEN_FILE`), as `token make --out FILE` writes one; goes before the operation. The token is never taken from the command line, where other users' `ps` would show it; a file other users can read is used with a warning |
| `--json` | the answer, or the refusal, as one line of JSON on stdout; with no operation, the list as JSON lines |

Its own exit codes: 0 done; 1 nothing found (404), Wavescribe failed, or a redirect; 2 the
request doesn't fit the route (400, 405, 413), no such operation, a `--body` that isn't a JSON
object, or a token file that can't be read or is empty; 3 no Wavescribe answers; 4 Wavescribe refuses as
things stand (409, or a limit: 429); 5 the token isn't allowed (none, a wrong one, or without
the scope).

## `wavescribe jobs`

Shows or sets where the assistant's jobs run: questions, digests, rules in words, the checks of
keyword alerts and rule suggestions
([MODELS.md](MODELS.md#run-a-job-somewhere-else)). Through the `serve` running in this home
when one answers, so a change takes effect at once; else on this home's files, for its next
start. With no subcommand it is `jobs show`.

| Option | What it does |
|---|---|
| `--url URL` | the running `wavescribe serve` (default: the one running in this home); given, it must answer |
| `--token TOKEN` | a token, for a Wavescribe on another machine (default: `$WAVESCRIBE_TOKEN`); with one, given or from the environment, a Wavescribe must answer: the files here are never changed with a token |
| `--json` | print what the server answers, as JSON |

### `wavescribe jobs show`

Where each job runs, its model and address, whether a key is kept (never the key), how it
fares (on the built-in model for now, and why), and which kinds of radio may go online.

### `wavescribe jobs look`

Looks for model programs answering on this Mac now (Ollama, LM Studio, llama.cpp and others),
on their usual ports, at `127.0.0.1` and `::1` only, and lists their models. None of them is
tested by Wavescribe.

### `wavescribe jobs set`

`jobs set assistant --source SOURCE …` sets where the assistant runs. It replaces what was set
before.

| Option | What it does |
|---|---|
| `--source SOURCE` | `built_in` (the default model), `program` (a model program you run) or `online` (a service, with your key) |
| `--address URL` | where it answers, the base the requests go under: `http://127.0.0.1:11434/v1` for a program on this Mac; another computer and an online service need `https://` |
| `--model NAME` | the model, as the program or service names it |
| `--program ID` | which program it is (`ollama`, `lmstudio`, `llamacpp`, `omlx`, `jan`, as `jobs show` names it), or `generic` |
| `--mine` | another computer of yours, at an address on your own network: only how it is named; it gets only what may go online |
| `--plain-http` | plain `http://` to another computer at an address on your own network; no key is sent with it |
| `--fallback FALLBACK` | when it fails: `built_in` (the default) or `none` |

### `wavescribe jobs key`

`jobs key assistant` keeps the key for the assistant's address, in the Keychain: it asks for
it without showing it, or reads one line from standard input (`… jobs key assistant <
keyfile`). It is never taken on the command line, and nothing prints it back.

| Option | What it does |
|---|---|
| `--forget` | forget the key kept for it |

### `wavescribe jobs test`

`jobs test assistant` sends one small request, holding no radio text, to where it runs, and
says whether it answers and knows the model. Exit code 1 when it doesn't.

### `wavescribe jobs online`

`jobs online` says, for each kind of radio, whether what it says goes to the assistant's model
when it runs online, as **What may go online** on the page does; `jobs online amateur` says it
for one kind. `jobs online amateur on` lets what amateur radio says go there; `off` stops it.
`utility`, `private` and `digital` likewise. Broadcast always may; every other kind is off until
you turn it on. Turning one on prints that kind's warning first: in some countries passing on
what was heard there is against the law, and you take responsibility for it. It then waits until
you have confirmed you may let that kind leave this Mac (`wavescribe radio confirm amateur
send-out`, or on the page): it says so, exits 1 and changes nothing until then; it never
confirms for you. `--json` prints the kinds as the server answers them
([AGENT_TOOLS.md](AGENT_TOOLS.md)). For private radio, that is fine for your own radios, and passing on other people's
conversations is against the law in many countries: check yours. Wavescribe has no digital
decoder, so there is nothing of digital radio to send today.

## `wavescribe guides`

The guides' short videos for each screen of the page. They come with a version that lists
them; a version that lists none offers none, and these commands say so.

### `wavescribe guides videos`

Which screen videos this version lists and which are on this Mac (`list`, the default): their
size, what of it is left to download, who made them and under what licence, and for each screen
where its video is: in the folder that comes with Wavescribe, in the downloaded copy, or not on
this Mac, and whether it was recorded on an earlier version of its screen. A file counts only
when its checksum matches the list. Listing reads this Mac's files only.

| Option | |
|---|---|
| `--json` | print the listing as one JSON line ([AGENT_TOOLS.md](AGENT_TOOLS.md)) |
| `--data DIR` | the data folder the downloaded copy is in (default `data`) |

### `wavescribe guides videos list`

The listing, as `wavescribe guides videos` prints it.

### `wavescribe guides videos download`

Downloads the videos not on this Mac, all at once, from where the list says they are published,
over https only; this is the only one of these commands that reaches the internet. Each file is
checked against the list before it is kept. A download that stops (Ctrl-C) keeps what it
finished, and the next one continues it. It says why in plain words when it fails, and exits 1.
It waits for the terms of use, as every download does. The page's own download of them is
stopped on the page, or with `wavescribe api stop-guide-videos`.

### `wavescribe guides videos remove`

Removes the downloaded copy, and says what it freed. The videos that come with Wavescribe are
never removed. Refused while they are being downloaded.

## `wavescribe record`

`record STATION` saves a station's internet stream to a WAV clip (16 kHz, mono) for comparing
speech models with `uv run python scripts/bakeoff.py` from the Wavescribe folder
([MODELS.md](MODELS.md)). Broadcast audio is copyrighted: a clip is for your own comparison, on
this machine.

| Option | What it does |
|---|---|
| `--minutes MINUTES` | how long to record (default 15) |
| `--out FILE` | where to save it (default `data/bakeoff/<station>-<time>.wav`) |
| `--config FILE` | the stations file (default `config/stations.toml`; a home without one has only the stations added on the page) |

## Exit codes

| Code | When |
|---|---|
| 0 | done; also `serve` that stopped because its `--parent-pid` process ended, or because it was asked to (`wavescribe stop`, `POST /api/v1/stop`) |
| 1 | it couldn't be done, with the reason after `wavescribe:`; also `search` and `alerts check` with no match, `recent` with nothing to print, `doctor` with something broken, `pause`, `resume`, `stop` and `stations` with no `serve` running in this home, and `stop` when it still runs 30 seconds after it was asked |
| 2 | a command or an option it doesn't take, or a value it refuses; also a `--home` that can't be made or isn't a folder; `serve`: a `--config` that names no file, an alerts file whose rules are wrong, or a station named that isn't one (a file that can't be read at all doesn't stop it: what it holds is left out, and said); `listen`: no station at all |
| 3 | `serve`, `listen`, `radio tune` and `radio watch`: another of them is running with this home (the message names its pid, and its page's address when it has one); `service status`: the service isn't running |
| 4 | `serve`: another program listens on its `--port` (the message names it when it can) |
| 5 | a command that reads this home's data, written by a newer Wavescribe that this one can't read (the message names that version) |
| 2, 3, 4, 5 | `api` and `mcp`: see [`wavescribe api`](#wavescribe-api) and [`wavescribe mcp`](#wavescribe-mcp) |
| 130 | stopped with Ctrl-C (SIGINT); `api` then exits 0, and `stations translate` cancels the request and exits 1 |
| 143 | stopped with SIGTERM (`kill`, or the background service stopping) |
