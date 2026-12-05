# Wavescribe as a component: the feed, outputs and remote stations

Wavescribe works fully on one machine with nothing else. It can also be part of something
bigger. Another program can read what it hears (the **feed**), it can push what it hears to
other programs (**outputs**: webhooks and live pushes), and one Wavescribe can follow the
stations of others (**remote stations**). That last one lets a central server show and alert
on many places' local radio.

The feed, outputs and remote stations carry text and metadata, never audio: an `audio_url`
points back at the machine that kept the recording. With `serve --lan`, devices on your network
can play that audio on the page, as they can read the text.

## Event format (version 1)

The pull feed and the pushes carry the same JSON objects.

```json
{
  "type": "utterance", "version": 1, "id": 4182,
  "node": {"name": "kitchen-mac", "url": "http://kitchen-mac.local:8765"},
  "station": {"id": "radio-example", "name": "Radio Example", "language": "es", "privacy": "broadcast"},
  "time": "2026-11-26T14:03:12Z", "t_start": 1795701792.1, "duration": 6.2,
  "language": "es",
  "text": "El tráfico en el puente está cortado en los dos sentidos.",
  "translations": {"en": "Traffic on the bridge is closed in both directions."},
  "flags": [], "rules": ["roads"],
  "audio_url": "http://kitchen-mac.local:8765/api/segments/4182/audio.wav"
}
```

Utterance fields:

- `id`: the segment id on the machine that heard it. It grows in the order lines are
  transcribed, which isn't always the order they finish (see *Resuming*).
- `text`: what the speech recogniser wrote, in the station's language.
- `translations`: the languages that machine translates this station into.
- `flags`: notes from the ASR checks. For example, `lang:es` means it sounded like Spanish,
  `repetition` that a phrase was repeated four or more times inside a longer message, and
  `rechecked` that Whisper listened again to a line heard in another language: without `lang:`
  beside it, Whisper heard the station's language and the text is its transcript. A
  translation that was left out says so too: `untranslated:<language>:<why>`, where why is
  `declined` (the model said it can't translate the line), `remark` (it wrote about the text
  instead), `too_long`, `empty`, `failed` (the model raised, or couldn't be loaded),
  `no_model` (no translation model was ready when it was heard: none downloaded yet, say) or
  `busy` (the machine was too busy: the station's translation was paused while it caught up,
  or the line waited too long; nothing translates it later by itself); the line then comes
  without a translation into that language. A line translated afterwards, when someone asked
  for it (`wavescribe stations translate`), carries `translated:<language>:later` in place of
  that flag, with the translation, when read again (`/feed/v1/utterances`, search); the live
  stream and the webhooks carried it when it was said, and don't send it again. `weak` means the line came from a
  broadcast FM station on a receiver and its audio was hissy: the station was only just above
  the noise, so the words may be the speech recogniser's guesses. Such a line raises no alert
  above `low`, and digests and Ask leave it out. Internet streams, NFM and AM never carry it.
- `rules`: the alert rules this utterance tripped.
- `node.id`: the sending machine's id, random, made at its first start and kept in its
  `config/ui.toml`. It says nothing about the machine. The commands' `--json` carry it too,
  once Wavescribe has started in that folder.
- `"via"`: only on a line the sender took from another machine: the ids of the machines it
  passed through before the sender, the one that heard it first. Wavescribe refuses a pushed
  or followed line that already passed through it, or through more than 8 machines, so two
  machines that push to each other never echo a line back and forth.
- `audio_url`: appears only when the recording is kept and the machine's address is known.
  It plays once the recording is written, a moment after the line comes (until then it
  answers 404); where the machine couldn't write a line's sound in time, it never plays.
  That address is `node.url` (below): the *Public URL* when one is set (Settings → Connections
  → *For other programs*), else this machine's own.
- `node.url`: the *Public URL* when one is set. Otherwise `http://localhost:<port>`, or with
  `serve --lan` the machine's private IP address on the LAN, looked up in the background again
  every 10 minutes (a minute after a lookup that failed), and `null` when it has none or before
  the first lookup answers. No request waits for it. Never its hostname: that often holds the
  owner's name, and events travel. `node.name` is the name set on the page, `wavescribe` until
  then.
- `station.privacy`: the station's privacy class on the machine that heard it (`broadcast`,
  `amateur`, `utility`, `private`, `digital`; see [RADIO.md](RADIO.md)). A machine that takes
  the text in keeps it, quotes it in alerts and passes it on by its own rules for that class.
  The class is the sender's statement: a sender that leaves it out is taken to send broadcast,
  so a program that pushes radio that isn't broadcast must say so. A class the receiver doesn't
  know is handled as `private`. Once a sender states a stricter class, the station is handled
  by it from then on. On the receiving machine, `privacy` on a remote station in
  `stations.toml` (pulled or `remote = "push"`) sets the least strict class its text gets:
  what the sender says can make it stricter, never looser. Private radio is the stricter of
  private and digital: a station set private stays private when its sender says digital. What
  was kept leaves only where both the class it was heard under and its station's class now
  may, so text kept before a station became stricter goes by the stricter class; what an
  earlier version kept of a remote station classed digital, with no class or as digital, goes
  only where private radio may, and an alert kept so stays here as private radio's does.
  That is only for what was kept before this version last started after an earlier one,
  which the store notes without changing any row, by the lines and alerts kept by then, not
  by their times, so neither a sender's clock nor this machine's moves one past it: what is kept and raised since carries the
  class its sender said, so an alert raised now on such a station goes by that and the station's class, as its
  live lines do. No line or alert kept here is removed, and the class a line was kept under
  is not rewritten: how long text is kept stays the class it was heard under's. A delivery of
  an alert that now stays here, still waiting for a webhook or a push, is let go unsent.

```json
{
  "type": "alert", "version": 1, "id": 77, "node": {"name": "kitchen-mac", "url": "…"},
  "rule": "water", "kind": "keyword", "severity": "high", "status": "delivered",
  "time": "2026-11-26T14:05:40Z", "first_at": 1795701740.0, "last_at": 1795701940.2,
  "mentions": 3, "terms": ["Wasser abgestellt"], "reason": null, "checked": null,
  "station": {"id": "example-fm", "name": "Example FM", "language": "de", "privacy": "broadcast"},
  "stations": [{"id": "example-fm", "name": "Example FM", "language": "de", "privacy": "broadcast"}],
  "language": "de", "text": "…what was said…", "translations": {"en": "…"},
  "context": [{"id": 4180, "time": "…", "station": "example-fm", "text": "…", "translations": {}}],
  "segment_id": 4181,
  "audio_url": "…/api/segments/4181/audio.wav", "cap_url": "…/api/alerts/77.cap",
  "page_url": "…/#/alert/77", "change": "new"
}
```

Alert fields:

- `change` (live events and pushes; not in `/feed/v1/alerts`, but under `serve --no-store`
  that list carries each alert's last one): what this event is about. An
  alert is one incident: a story repeated on the air is one alert whose `mentions` grow, and it
  ends once nobody mentioned it for the cooldown (15 minutes by default); the next mention is a
  new alert with a new `id`.
  - `new`: the alert was announced for the first time.
  - `escalated`: announced again because it got more serious (`severity` rose).
  - `reminder`: still being mentioned, at most once per `remind_minutes` (an hour by default).
  - `ended`: a station alert is over (the station's audio is back).
  - `update`: nothing was announced: another mention folded in, a translation added, a
    delivery outcome recorded, or an alert opened while it is still being checked (`pending`).

  `/feed/v1/events` sends every change, so a program that reacts to alerts should act on
  `change != "update"` (or only on `new`) and treat `update` as fresh numbers for an alert it
  has seen. Pushes to outputs only ever carry `new`, `escalated`, `reminder` and `ended`.

- `kind`: `keyword` or `llm` (a rule written in plain language and checked by the LLM), or a
  station alert: `silence` (a station gone silent) or `traffic` (an FM station's RDS traffic
  announcement). A station alert's `text` is Wavescribe's own wording, in English (`language`
  `en`), with no words heard and no `terms`; when a silent station's audio is back, a second
  event for the same alert carries "Audio is back on …" as its `text` and `reason`.
- `reason`: the LLM's one-line reason, when it was involved. While lines flagged `weak` (heard
  through hiss on a weak FM station) hold an alert at `low`, it ends with "weak signal: capped at
  low", or is only that; it goes once a line heard clearly raises the alert.
- `checked`: for a keyword rule whose matches the LLM confirms (`verify`), whether it did.
  `true`: the LLM confirmed the match the alert's `severity` comes from. `false`: that match
  was raised without the LLM's answer (none loaded, too busy, a failure, no answer in time),
  `reason` starts with "not checked by the LLM" and says why, and `severity` is one step below
  what a confirmed match gets, unless the rule has `unverified = "announce"`. `null`: nothing
  was to be checked (any other rule), or the answer hasn't come yet. It can change during an
  alert, with an `update` or an `escalated` event: a later match the LLM confirms makes it
  `true`, and one that raises the severity unchecked makes it `false`. The alert's CAP document
  (`cap_url`) has it as the parameter `checked`, and a `text` output's first line says "not
  checked" after the severity.
- `text`: in pushes, what was announced (the latest mention when it got more serious); in the
  feed, the alert's first quote. In the source language.
- `translations`: only translations checked to be in their target language.
- `context`: up to two utterances stored just before its first mention (`segment_id`), on
  the same station, oldest first, each with `id`, `time`, `station` (its id), `text` and
  `translations`. What may not leave this machine is left out, and a station alert has none.
  An output sends as many as its `context` setting says (0 to 10).
- `status`: where the alert stands on this machine. `pending` while it is checked or its
  translations awaited; once announced, `delivered` (every action worked), `partial` (some
  reached someone), `failed` (none did) or `logged` (it had no action but the log);
  `covered` when another alert announced the same sentence; `muted` when its rule was muted
  on the page, so it was kept and not announced (no push is sent for it). An alert seen as
  `pending` comes again with its new status; only the feed sends those (`change`: `update`).
- `cap_url`: the same alert as a CAP 1.2 document. On the Wavescribe machine,
  `uv run wavescribe alerts cap <id>` prints it, with the number `wavescribe alerts` shows.
  Its scope is `Restricted`, never `Public`, with a `<restriction>` saying it was made by
  machine for the system it was sent to and is not an official warning; its note ends with
  "Not an official warning.", and `senderName` is "Wavescribe (machine transcription): " and
  the stations. Its status is `Actual`.
- `page_url`: the page, open at this alert: the alerts show it, open, and its station's column
  scrolls to what was said (on a phone the alert sits above the column). An alert no longer
  kept opens the page with a note saying so. The page reads that alert through
  `GET /api/v1/alerts/{id}` ([API.md](API.md)).
  `cap_url` and `page_url`, like `audio_url`, appear only when the machine's address is known.

A batch, used by pushes that batch utterances, is
`{"type": "batch", "version": 1, "node": {…}, "events": [ … ]}`.

The sample an output's *Test* button sends, utterance or alert, also carries `"test": true`.
Real events never have it. Drop a test event or only log it: a Wavescribe that takes pushes
checks it like a real one and keeps nothing.

## Pull: `/feed/v1`

| Request | What it returns |
|---|---|
| `GET /feed/v1/events` | Server-Sent Events: `utterance` and `alert` by default. Filters: `?events=utterance,alert,status`, `?stations=a,b`; `?langs=en` keeps only these translations, and every line still comes. With `notify` among the events, a program on this machine shows the notifications ([below](#showing-the-notifications-in-another-program)). |
| `GET /feed/v1/utterances` | What was said, in the order it was stored (by `id`): `?since=<epoch>&until=<epoch>` or `?since_id=<id>` (a segment id, or a live stream's event id), `?stations=`, `?langs=` (which translations to include), `?limit=` (500 by default, up to 10,000; counts only what this machine may give), `?format=json\|ndjson\|csv`. A page cut at the limit goes on with `?since_id=<its last id>`, with nothing skipped. A line still being translated is there without its translations. Without the store (`serve --no-store`) it gives the latest lines held in memory and ignores `since`, `until` and `since_id`. |
| `GET /feed/v1/alerts` | The 30 newest alerts, newest first; with `?since=<epoch>`, those raised or repeated since then (the newest 500 at most). |
| `GET /feed/v1/catches` | What band watches caught, newest first, each with the words heard in it, in the shape `wavescribe radio catches --json` gives ([AGENT_TOOLS.md](AGENT_TOOLS.md)) but without your notes: `?hours=` (24; 0 for everything kept), `?mhz=` with `?width_khz=` either side, `?stations=`, `?limit=` (100 by default, up to 500). Only catches on radio whose text may leave this machine ([RADIO.md](RADIO.md)). |
| `GET /feed/v1/stations` | Stations: language, translation languages, running, connected, last heard, lag, and `rds`: what an FM station on a radio receiver sends about itself ([RADIO.md](RADIO.md#what-an-fm-station-sends-about-itself-rds)), null otherwise. |
| `GET /feed/v1/node` | This machine: `name`, `url`, `id`, `version`, `feed_version`, `stations` (how many it shows you), `translation_languages`, `store` (whether history is kept) and `ask` (whether Ask works). |
| `GET /healthz` | `{"ok": true}` once models are loaded (503 before). It needs no token. |
| `GET /api/hello` | Where this Wavescribe is and how it stands: the [ready file](#starting-wavescribe-from-another-program)'s fields with `paused`, `stations` (how many there are: 0 in a new home, which the page meets with its first question), `listening` (how many stations run now), `ready` (as `/healthz`), `state` and `problem` (as in the status event), the model `downloads`, `mac_app` (true when a packaged build started this server, which sets `WAVESCRIBE_APP=1`), `notifier` (`app` while a program on this machine [shows the notifications](#showing-the-notifications-in-another-program), `none` while it says they are turned off, else `server`) and `microphone_question` (true while something waits on the Mac's question about the microphone: a test of the sound, or a station on an input starting; the Mac app asks it then). It needs no token and no header; another machine gets it without `pid`, `home`, `notifier` and `microphone_question`. |
| `GET /metrics` | Prometheus text: stations running and connected, utterances, queues, drops, lag, outputs, memory footprint, free disk, power draw. |

**Resuming.** Utterances finish out of order: one whose translation waited behind a busier
station, or that Whisper re-checked, finishes after later ones. So each `utterance` event's
`id:` is a resume point rather than a segment id (the event's own segment id is its `id`
field): `<low>` or `<low>,<id>,<id>…`. Every utterance up to segment id `low` that the stream
may send has been sent, and so have the ids after it; `low` stays just below the oldest line
still in flight on the stations you follow. Treat it as text and send it back as it came.
To go on after a restart, keep the last event id, not the last `id` field: `since_id=197`
takes everything up to 197 as sent, so a line 196 that finished after 197 would never come.
`wavescribe follow` gives the event id on each line as `resume` and keeps it with `--resume FILE`
([AGENT_TOOLS.md](AGENT_TOOLS.md), *Stopping and going on*).

EventSource sends the last one back as `Last-Event-ID` when it reconnects (a client that opens a
new stream passes it as `?since_id=`). The feed then replays the lines that finished since (up
to 1,000), sends those still being translated when they finish, never unfinished, and goes on
live: each line once.

A stream holds up to 1,000 events its reader hasn't taken yet. A reader that falls further
behind is ended there, rather than the stream going on past what it couldn't hold, since its
resume point would then say those were sent. It comes back with its last event id, as after any
drop, and the replay brings the utterances it missed; the other events of that time (alerts,
status) aren't replayed.

A resume can still send a few lines again: the id lists at most 64 lines sent past `low` (more
finish while an old one waits only on a very busy machine), and a replay cut at 1,000 sends the
rest on the next resume. **Skip an utterance whose `id` you already have** (with the same
text); `wavescribe follow` and remote stations do. Alerts carry no `id:` and aren't replayed:
ask `/feed/v1/alerts?since=` for those raised meanwhile. After a restart, a client that kept no
id can ask for `?since=<epoch>`. Pass `?events=status` to get a status event every 10 s, and at
once when listening is paused or resumed:

```json
{"type": "status", "stations": [{"id": "news", "running": true, "connected": true, "…": "…"}],
 "time": 1777882502.1, "paused": false, "state": "problem",
 "problem": "Harbour Talk: down: no audio for 30 s (and 1 more)"}
```

`stations` is what `/feed/v1/stations` gives. `state` is one of `loading` (the models aren't
loaded yet), `paused` (listening is [paused](#starting-wavescribe-from-another-program)),
`problem` (a running station is down or reconnecting, as the page's Health tab shows it; a
station still making its first connection isn't one; a model couldn't be loaded, said with why
and when Wavescribe tries it again; or no station runs while radio stations that are on wait
for a receiver, unplugged or in use by another program, say) and `listening`.
`problem` says which, in a few words, while `state` is `problem`, and is null otherwise: for
waiting stations, the sentence Radio says (`Receiver A isn't plugged in.`), or the first
of them and how many others there are (`Receiver A isn't plugged in (and 1 more).`). A station
that waits while another one runs, an internet station say, isn't one: something is heard. A
problem is said once it has lasted 5 seconds (a handover between receivers or a stream's first
reconnect heals sooner, and is never said), keeps its place while its sentence changes, and
goes 2 seconds after it has gone. The page's own `status` (in `/api/state` and its `status` events) and Settings → Health's
`/api/v1/health` carry the same `state` and `problem`. On this machine it also has
`notifier`, as in `/api/hello`, and comes at once when that changes.
`/api/v1/health` also has `memory`, Wavescribe's own memory in GB rounded to 0.1, which
Health says in one line: `footprint_gb` (what Activity Monitor's Memory column shows; null off
macOS), `peak_footprint_gb` (the most since it started; off macOS the most resident), and MLX's
own counters, each null while MLX isn't loaded: `mlx_active_gb` (in use, the models' weights
among it), `mlx_cache_gb` (freed and kept to use again, at most 1 GB unless
`WAVESCRIBE_MLX_CACHE_GB` says otherwise) and `mlx_peak_gb` (the most in use at once). Beside
them, `budget_gb` is this machine's budget for Wavescribe as Settings → Languages counts
it (its memory less 6 GB, within what the graphics processor may use; `WAVESCRIBE_MEMORY_GB`
changes it; with a graphics card of its own, the computer's share alone, since `footprint_gb`
leaves the card's memory out), and `over_budget` whether `footprint_gb` is above it; on a Mac both stay null until
MLX is loaded, since the budget is read through it. Health then says so on its memory line; it
isn't an alert.

Pass `?events=rds` (beside the kinds you want) to get each change in what an FM station on a
radio receiver sends about itself ([RADIO.md](RADIO.md#what-an-fm-station-sends-about-itself-rds)): `changed` holds each field that
changed, with its new value. These carry no `id:` and aren't replayed;
`/api/v1/rds/changes` gives the last ones kept.

```json
{"type": "rds", "id": 41, "station": "fm-news", "time": 1764403205.2,
 "changed": {"rt": "Traffic: the ring road is closed", "rt_plus": {}}, "untrusted": true}
```

```sh
curl -N "http://kitchen-mac.local:8765/feed/v1/events?stations=radio-example"
curl "http://kitchen-mac.local:8765/feed/v1/utterances?since=$(date -v-1H +%s)&format=csv" > hour.csv
```

In CSV, a cell that starts with `=`, `+`, `-`, `@`, a tab or a carriage return gets a leading
apostrophe, so a spreadsheet doesn't run it as a formula.

`since`, `until` and `limit` that aren't numbers, and a `since_id` that is neither a segment id
nor an event id, get a 400 that names the parameter: `{"error": "bad parameter: …"}`;
`/feed/v1/catches` says what a valid query is instead. A
`limit` out of range is held to 1–10,000. A `Last-Event-ID` header that isn't an event id is
ignored, and the stream starts live. Unknown parameters and `events` values are ignored.

**From a web page.** The feed sends no CORS headers, so a browser lets only a page from the
same origin read it: one Wavescribe serves itself, or one served through the same proxy.
A page elsewhere gets nothing, ticket or not; read the feed from your server, or have your
proxy add the CORS headers you want. Tickets are for clients that can't set a header, such as
an EventSource on such a page.

## Who can read what

`serve` prints one line when it starts saying which of these holds.

Until the terms of use are accepted ([TERMS.md](TERMS.md)), a read let in by a feed token
(`/feed/v1/events`, `utterances`, `alerts`, `catches`), a question and a digest answer 409
`{"error": …, "code": "terms"}`; a reader set up before a changed text carries on.

| Who | The page's data: what was said, alerts, catches, audio, live events; `/api/v1`'s reader (below) | The feed: `/feed/v1`, `/metrics` | Asking questions and for digests (`/api/v1/ask`, `/api/v1/digest`, `/api/v1/digest/{id}/cancel`) | Controls (what the page changes through `/api/v1` with no token, start and stop, reading a digest aloud: `/api/v1/digest/speak`, `/api/v1/digest/speech/stop`, showing the notifications: `notify` on the live feed, `/api/notify/…`) |
|---|---|---|---|---|
| This machine | yes, no token; behind a proxy as through it, unless the request carries the control key (`wavescribe token`, the agent tools) | yes, no token; behind a proxy likewise | yes; behind a proxy likewise | yes; behind a proxy only with the control key (`wavescribe token`, the agent tools) |
| The LAN (`serve --lan`) | yes, no token | no token until the first feed token is made; then a `read` token | only with `serve --allow-remote-ask` | never |
| Through a proxy (`serve --behind-proxy`, or a request carrying a proxy's header) | a `read` token, unless `serve --public-read` | always a `read` token | only with `--allow-remote-ask`, and a `read` token unless `--public-read` | never |

- **Everyone:** the page itself (its HTML, scripts and icons), `/healthz` and `/api/hello` need
  nothing.
  Pushing to `/feed/v1/ingest` always needs a `push` token, even from this machine, as JSON
  (`Content-Type: application/json`): otherwise any web page open on the machine could post
  events and set off alerts.
- **The page's data** is every `GET` under `/api/` but the controls, and `/audio/`: among them
  `/api/state`, `/api/events`, `/api/history`, `/api/search`, `/api/alerts`,
  `/api/guides` (the user guides),
  `/api/alerts/<id>.cap`, `/api/catches` (what radio watches caught: frequencies, times, words),
  `/api/segments/<id>/audio.wav` (the feed's `audio_url`) and `…/audio.pcm`, and
  `/audio/<station>.pcm`. Without a token where one is needed, the answer is 401 with
  `{"error": …, "token_required": true}` and `WWW-Authenticate: Bearer`. The page reads the
  days a station has text on and the summaries kept from `/api/v1` (*The page's reads in the
  API*, below), and so does any program.
- **`/api/v1` with no token** reads along wherever the page's data needs none: what was said, the
  alerts and the digests, as a `read` token used from another machine reads them, on this machine
  too unless the request carries the page's header, not through a proxy or with the control key
  (then it is the page). It asks, and asks for or cancels a digest, where the *Asking* column
  says; every other route of `/api/v1` needs a token ([API.md](API.md#tokens) lists its routes).
- **On the LAN** there is no login: anyone on your network reads the page, what it heard and its
  recordings, as they could listen to the radio in the room. Use `--lan` only on a network you
  trust. Feed tokens guard the feed there, not the page.
- **Asking** runs this machine's LLM, which is then busy for everything else, so another machine
  may ask only when `serve --allow-remote-ask` lets it. Otherwise the page there shows Ask as
  unavailable (`ask` in `/api/state` says why, `ask_code` is `remote_off`) and `POST
  /api/v1/ask` is refused with 403 `remote_ask_off`, with a token or without one; digests
  likewise (`digest` and `digest_code`). With no model that writes in this run (none
  downloaded, or a translator that only translates), `ask_code` and `digest_code` are
  `no_llm`, and `POST /api/v1/ask` and `POST /api/v1/digest` are 409 with `"code": "no_llm"`.
  Once the model that writes is downloaded (this machine's page offers it right there), the run
  takes it up and both work, without a restart. When that model is there but couldn't be loaded (not
  enough free memory, its files damaged or gone), the question ends at once with an `error`
  event whose `code` is `no_model`, and the digest is 409 with `"code": "no_model"`, each saying
  why in plain words and what to do; the technical text is in Settings → Health. The same when
  the assistant runs in a model program or online and that gave no answer, with nothing to fall
  back on; another machine is told only that no model could answer, not where it runs.
- **The `X-Wavescribe` header.** Every control through the page's own routes (the control
  centre and the like), with a token or without, and every request to `/api/v1`
  with no token that asks, makes or cancels a digest, must carry the header `X-Wavescribe: 1`,
  from this machine too; a request to `/api/v1` with a token needs none, as its token is judged.
  Without it a control is 403 with `{"error": "missing X-Wavescribe header", "code":
  "no_header"}`, and a question
  or a digest 401 with `"code": "token_required"` (from another machine while asking from there
  is off, 403 `remote_ask_off`, as *Asking* says). A form on another website can't set it, so
  a page open in your browser can't spend the model or press a control. The feed (`/feed/v1`)
  doesn't need it.
- **Through a proxy.** A request carrying `Forwarded`, `X-Forwarded-For`, `X-Real-IP` or `Via`
  came through a proxy, so it is another machine's even when it connects from this one: it is
  read-only, counts against the limits for other machines, and needs a token as in the table.
  The address in those headers is never trusted or used for anything else. A proxy that adds
  none of them makes every visitor look like this machine, controls included: start Wavescribe
  with `serve --behind-proxy` whenever a proxy or tunnel forwards to it.
- **Over the internet:** put Wavescribe behind a reverse proxy with TLS and start it with
  `serve --behind-proxy`. Set the proxy's public name as the *Public URL* first (*Settings →
  Connections → For other programs*): requests that name the machine any other way get 421.
  `--public-read` lets anyone who reaches the proxy read the page without a token; the feed
  still needs one.
- **What leaves this machine:** to every other machine, radio whose class keeps its text here
  (by default everything but broadcast and streams) is invisible, and its alerts reach them
  without words. The feed's words (`/feed/v1/events`, `utterances`, `alerts`, `catches`) are
  what may leave, also when a program on this machine reads them; its station list,
  `/feed/v1/node`, `/metrics` and the status event's `stations` show this machine every
  station. A station on a microphone gives nothing of what it writes down, whatever its kind,
  until the person lets it out (docs/API.md, sound inputs).
- **By the machine's name only:** every request must name the machine in its `Host` header
  (`localhost`, `127.0.0.1`, `[::1]`, a `.localhost` name, the machine's own name or an
  address); from other machines a `.local` name and the public URL's host count too. Anything
  else gets 421, so a website whose name is made to resolve to 127.0.0.1 (DNS rebinding) can't
  reach the page's controls.
- **Tokens** (the page calls them access codes) are made on the page (*Settings → Connections →
  For other programs → Access codes*), or with `wavescribe token` on the Wavescribe machine, with
  a scope:
  - `read`: the feed, and the page's data through a proxy;
  - `push`: `/feed/v1/ingest`;
  - `control` and `admin`: the API for programs ([API.md](API.md#tokens)); each reads the feed
    too. One made for the Wavescribe machine alone (the default) isn't taken from other machines
    or through a proxy, for the feed either, and doesn't make the LAN need tokens.

  Behind a proxy the page's controls are off, even on the Wavescribe machine, so there the
  command is the way. Run it with the home Wavescribe runs with (its folder, or the same
  `--home`), while it runs:

  ```sh
  uv run wavescribe token make --label "kitchen screen"   # prints the token once
  uv run wavescribe token make --scope push --label "valley node"   # one that may send events here
  uv run wavescribe token list                            # ids, scopes, labels
  uv run wavescribe token revoke 3f9c0a1b                 # by the id the list shows
  ```

  It reaches the running Wavescribe through `data/control.key`, a random key `serve` makes
  once, readable by you only. A request from this machine's own address that carries it counts
  as this machine's, proxy or not; the command sends it only to this machine (`--url` must be
  `localhost`). Keep the file as private as `config/ui.toml`, and delete it to make a new one
  at the next start.

  Send a token as `Authorization: Bearer <token>`. An `Authorization` header that holds no
  `Bearer` token (a proxy's own login, say) is answered 401, also from this machine, and a
  `?token=` beside it isn't taken. A token is shown once and only its SHA-256 hash
  is kept, in `config/ui.toml` (mode 0600). Deleting a token ends the streams opened with it
  at once (the feed, the page's live events and audio), and its unused tickets stop working.
- **Where a header can't be set** (a browser's EventSource), trade a `read` token for a stream
  ticket and put that in the URL: `POST /feed/v1/ticket` with the token in the
  `Authorization` header (never in the URL) returns `{"ticket": "wsk_…", "expires_in": 60.0}`,
  then `GET /feed/v1/events?ticket=wsk_…` (or `/api/events?ticket=…`) opens the stream. A
  ticket works once, within 60 s, and only for reading, so one found in a log is spent. An
  EventSource reconnects with the URL it was given, which no longer works: close it, get a new
  ticket and open a new one with `?since_id=<the last event id>` (EventSource keeps it as
  `lastEventId`). `?token=<token>` still works but is logged as a warning (at most once an
  hour): a token in a URL ends up in logs, here, in browsers and on any proxy.

  ```sh
  T=$(curl -s -X POST -H "Authorization: Bearer $TOKEN" "http://kitchen-mac.local:8765/feed/v1/ticket" | jq -r .ticket)
  curl -N "http://kitchen-mac.local:8765/feed/v1/events?ticket=$T"
  ```

## Push: outputs

Alerts can be missed, late or wrong: don't connect them to anything where a missed or a false
alert causes harm.

Nothing is sent until the terms of use are accepted ([TERMS.md](TERMS.md)): outputs wait, and a
test answers 409 `terms`. Outputs set up before a changed text carry on.

An output is a URL plus filters, set on the page (*Settings → Connections*) and saved in
`config/ui.toml`. Its name gives its id; a new output with the name of one that exists is
refused (400), so it never replaces that one and its secret or headers:

| Field | Meaning |
|---|---|
| `kind` | `webhook` (any program that takes a POST, the default), `ntfy` or `mesh` (below) |
| `events` | `alert`, `utterance`, or both |
| `rules`, `min_severity`, `stations` | which alerts go out (all rules, medium and up, all stations, by default) |
| `languages` | translations to include (all, by default) |
| `format` | `json` (the events above), `cap` (CAP 1.2 XML, alerts only), `text` (a readable line or two, for chat bots), `chat` (the same words as a chat service's incoming webhook takes them; below), `line` (an alert as one short line, alerts only; below) |
| `max_bytes` | `line` format: the longest line, in bytes of UTF-8: 200 by default, 40 to 4096 |
| `batch_s` | utterances: 0 sends each one; more sends one batch per window. Alerts are never batched: each goes when it is announced, which waits up to `translation_wait_s` (10 s by default, `[delivery]` in `alerts.toml`) for its translations: up to about 12 s after it was heard when the translator is busy |
| `headers` | extra headers, e.g. `Authorization` for the receiving end |
| `secret` | signs each request, see below |
| `context` | how many utterances before an alert's to include (2) |
| `alert_max_age_hours` | how long an alert that hasn't got there is still sent, counted from when it was raised: 24 by default, more than 0 and at most 168 (a week). The page's form has no field for it: it is read from the output's `[[output]]` in `config/ui.toml`, stays when the output is edited on the page, and is said under the output's *Advanced* ("Alerts older than 24 h aren't sent") |

**Delivery:**

- An alert goes out when it is announced (`change`: `new`), again only when it gets more
  serious (`escalated`), is still being mentioned an hour later (`reminder`) or, for a station
  alert, is over (`ended`); never for each mention. In `cap` format the first is a CAP `Alert`
  and the others are an `Update` with an identifier of their own, all in the same `incidents`.
  In `text`, `chat` and `line` format the first line says "(more serious now)", "(still being
  mentioned)" or "(over)", and "not checked" after the severity when the model couldn't check
  the match; in `cap` format that is the parameter `checked`.
- On a network error, 408, 425, 429 or 5xx, an alert gets six tries, 2, 4, 8, 16 and 32 s
  apart (about a minute), and utterances three (2 and 4 s apart).
- If the other end is still away after those, nothing is dropped: the events wait at the head
  of the output's queue and go again after 5 s, then 10, 20, 40 and every 60 s, until it is
  back (a central server restarting, a router rebooting) or, for an alert, until it is too old
  (below). The page shows the output as waiting. Any other answer (400, 401, 404, a redirect)
  fails the delivery and is not tried again.
- Each output has its own queue (2,000 events, waiting ones included; when it is full the
  oldest utterances go first, and the oldest alert only when nothing but alerts waits), so a
  dead endpoint never slows anything else. An alert goes before any utterances waiting.
- **Alerts wait through a restart, utterances don't.** An alert that hasn't got there is also
  a row in the store (the `outbox` table of `data/wavescribe.db`), written before the first
  try and removed once the other end answered 2xx or refused it for good. When Wavescribe is
  restarted, or crashes, in between, the next run sends what is left: it counts on from the
  tries so far and doesn't try sooner than the next one was planned. Utterances wait in memory
  only: a restart empties them. With `--no-store` alerts wait in memory only as well, and
  those that hadn't got there are lost with the run.
- **At least once.** An alert can arrive twice: when the other end got it and its answer was
  lost (a timeout, a crash straight after), it is sent again. Each alert delivery has an id,
  32 hex digits, in the `X-Wavescribe-Delivery` header and, in `json` format, in the event's
  `delivery_id`. It is the same on every try of that alert to that output, also after a
  restart: keep the ids you have handled and ignore one you have seen. A new message has a
  new id: every output has its own, and so has each time an alert is announced (`new`,
  `escalated`, `reminder`, `ended`). The id is random; it says nothing about the alert or
  this machine. A *Test* alert has one too; utterances have none.
- **Not as news a day later.** An alert that still hasn't got there 24 hours after it was
  raised (`alert_max_age_hours`) is given up, not sent late. The delivery log says so (`not
  delivered within 24 h of the alert: given up`) and the output's status counts it. There is
  no "never": with the queue's 2,000 this bounds what waits. The page says, for each output
  under *Settings → Connections* and *Health*, how many alerts wait and how long the oldest
  has ("2 alerts waiting, oldest 3 min"), and, since the output started or was changed, how
  many were given up as too old or dropped from a full queue (`alerts_waiting`,
  `alerts_oldest_age_s`, `alerts_expired`, `alerts_dropped` in its status).
- **Outputs that change.** An output that is edited goes on with the alerts that waited for
  it, at its new URL and in its new format, when it still asks for them (rules, stations,
  severity), without translations or context it no longer includes; its waiting utterances
  are dropped. One that is switched off sends nothing and keeps its alerts until they are too
  old. What waited for an output that was removed is dropped, at once or at the next start.
- **What is on disk.** A row holds the event as it is sent and nothing more, so no words
  from radio that isn't exported. Words the store itself doesn't keep never go there: an
  alert quoting radio whose class keeps no text waits in memory only, and a waiting row is
  removed when its words pass their class's days or the text retention (the output goes on
  trying from memory). At a start, words whose station was removed or is no longer exported
  are taken out before the alert is sent. The store commits as the rest of it does: a crash
  of Wavescribe loses nothing, a power cut or a system crash can lose the last moments.
- Every request is logged, with its status, attempts and time, and for an alert its delivery
  id and whether it had waited through a restart (`after_restart`). A failure says what
  happened in plain words, the technical text in brackets: "Nothing answered at that address
  (connection refused)", "No answer in time (timed out after 10 s)", "The service refused the
  message (HTTP 400: invalid_payload)", with the service's short answer when it gave one. An alert that was given
  up or dropped is logged as a failure with the reason. The page shows the log, an alert that
  waited through a restart marked "after a restart" and its delivery id on hover; it is also
  in the store's `deliveries` table.
- A redirect (any 3xx) is never followed: it is a failed delivery, not tried again, logged
  with its status and where it pointed (`HTTP 302: redirected to …; not followed`). The
  `Authorization` header, other headers you set and the signature go only to the URL you
  gave: set the final address.
- An edit keeps the secret and the headers' values, which the page shows as `•••`, only while
  the URL leads to the same server (scheme, host and port). Pointed at another server, the
  output drops them until you enter them again.
- The page's *Test* button sends one sample event, once, with no retries. It counts among the
  output's sent or failed, and the log marks it as a test (`"test": true`, `ref` `test`). A
  sample alert has `"rule": "test"` and `"status": "test"`; in CAP it is `<status>Test</status>`,
  and its `<restriction>` says it is a test, so a CAP consumer never shows it to the public.

**Chat.** The `chat` format posts what `text` sends, as JSON with the words under the two names
chat services' incoming webhooks read: `text` and `content`. A batch of utterances is one
message.

```json
{"text": "[HIGH] water · Radio Example\nWater will be cut tomorrow from 9 to 17.\n(Corte de agua mañana de 9 a 17 h.)",
 "content": "[HIGH] water · Radio Example\nWater will be cut tomorrow from 9 to 17.\n(Corte de agua mañana de 9 a 17 h.)"}
```

Make an incoming webhook in the service, put its address in the output's URL and choose
*Chat message* (the page chooses it by itself for Slack, Discord and Google Chat). The
addresses look like these (made-up ids and tokens):

| Service | URL |
|---|---|
| Slack | `https://hooks.slack.com/services/T0000000/B0000000/XXXXXXXXXXXXXXXXXXXXXXXX` |
| Discord | `https://discord.com/api/webhooks/000000000000000000/XXXXXXXXXXXXXXXXXXXX` |
| Mattermost | `https://mattermost.example.org/hooks/xxxxxxxxxxxxxxxxxxxxxxxxxx` |
| Rocket.Chat | `https://rocketchat.example.org/hooks/XXXXXXXXXXXXXXXXX/xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx` |
| Google Chat | `https://chat.googleapis.com/v1/spaces/AAAAxxxxxxx/messages?key=XXXXXXXXXXXX&token=XXXXXXXXXXXX` |

Discord reads `content`, the others `text`. Discord also gets `"allowed_mentions": {"parse": []}`,
so words heard on the air, such as `@everyone`, never ping anyone there. Google Chat
(`chat.googleapis.com`) refuses a field it doesn't know, so it gets `text` alone. Whoever has the address can post to the channel,
so keep it to yourself; Wavescribe keeps it in `config/ui.toml`.

**One line.** The `line` format is for channels that take small messages: an SMS gateway, a
pager, a radio. An alert is one line of text, at most `max_bytes` bytes of UTF-8 (200 by
default): the severity in brackets, with "not checked" when the model couldn't check the match,
the rule, the station, then the words as heard, in the station's language. It never carries the
translation: the rule matched those words, and they are the alert. Line breaks become spaces.
A longer line is cut, between whole characters (never inside a character's bytes, or between
a letter and its accent, or inside an emoji or a flag), and ends with "…":

```text
[HIGH] water · Radio Example: Corte de agua mañana entre las 9 y las 17 h en la zona norte.
[CRITICAL, not checked] fire (more serious now) · Ραδιόφωνο Παράδειγμα: Πυρκαγιά κοντά στη βιομηχανική ζώνη, ο καπνός κινείται πρ…
[MEDIUM] roads · 示例电台: 下午三点起桥附近道路封闭，请绕行市中心，并留意救援部门的最新通知。谢谢合作，祝大家平安，请转告家人和邻居，保持…
```

The last two are cut at 200 bytes.

200 bytes hold about 200 letters of a Latin script, 100 of Cyrillic or Greek, and 66 of
Chinese or Japanese.

**ntfy.** An output of the kind `ntfy` sends alerts to a topic on an [ntfy](https://ntfy.sh)
server, for the ntfy app on a phone to show as notifications. Its `url` is the server's address
and the topic, `https://ntfy.example.org/alerts-k3q9x`; a topic is letters, digits, `-` and
`_`, at most 64. There is no default server: alerts go to the server you name. **A public
server is a third party**, which sees every alert it passes on. A server on your own network
keeps them there (and a phone gets them while it can reach that network). Each alert is one
`POST` to that URL, as ntfy's publishing API takes it:

- the body is the message: the one-line form (`format = "line"`, the default for ntfy, with
  `max_bytes`), or the translation followed by the words as heard (`format = "text"`);
- `Title`: the severity, the rule and the station, `HIGH · water · Radio Example`. A title that
  isn't plain ASCII goes as an RFC 2047 encoded word (`=?UTF-8?B?…?=`), which ntfy decodes;
- `Priority` from the severity: low 2, medium 3 (ntfy's default), high 4, critical 5;
- `Tags`: an emoji name for the severity (`information_source`, `loudspeaker`, `warning`,
  `rotating_light`), which ntfy shows as the emoji, and the rule's id.

A server that asks for an access token gets it as `Authorization: Bearer <token>`, one of the
output's `headers`: kept in `config/ui.toml` and shown on the page as `•••`, as any header's
value. An ntfy output carries alerts only. Its filters, tries, outbox and age limit are a
webhook's: a busy server's 429 is tried again, a 401 or 403 is not.

```toml
[[output]]
id = "phone"
name = "phone"
kind = "ntfy"
url = "https://ntfy.example.org/alerts-k3q9x"
min_severity = "high"
headers = { Authorization = "Bearer tk_…" }
```

**Mesh (experimental).** *Not yet verified on real nodes.* An output of the kind `mesh` sends
each alert as a direct message to one node of a [Meshtastic®](https://meshtastic.org) LoRa mesh,
so that it can reach a node someone carries with no internet and no mobile network on the way.
It needs a Meshtastic node attached to this machine (by USB, or on the network) and the
`meshtastic` command-line program, which you install yourself (`pipx install "meshtastic[cli]"`;
it is GPL-3.0 and runs as a separate program, [LICENSING.md](LICENSING.md#external-programs)).
For each alert Wavescribe runs:

```sh
meshtastic [--port <serial port> | --host <address>] --dest '!1a2b3c4d' --sendtext '<message>' --ack
```

- **One node, never a channel.** `--dest` names the node, and that node acknowledges a direct
  message when it gets it. Wavescribe never sends to a channel or to every node (`!ffffffff` is
  refused). Which channels and keys the nodes hold is up to you.
- **The message** is one line of at most `max_bytes` bytes of UTF-8 (200 by default and at
  most; a packet carries 239 bytes, everything included): the time the alert was last heard
  (hours and minutes, by this machine's clock) and the station first, then the severity (with
  "not checked" when the model couldn't check the match), the rule and the words as heard,
  never the translation, cut on a word with "…":

  ```text
  15:03 Radio Example [HIGH] water: Corte de agua mañana entre las 9 y las 17 h en la zona norte.
  ```

- **Acknowledged, or not.** Wavescribe reads what the program prints, apart from the line where
  it repeats the message, so an alert's own words never read as an answer. A line with `ACK` and a
  clean exit is the node's acknowledgement: the delivery log says *acknowledged*. A `NAK`, or
  no answer within `timeout_s`, is *not acknowledged*: `sent to !1a2b3c4d, not acknowledged
  within 120 s: it may or may not have arrived`. That alert stays in the outbox and goes again,
  after the floor below, then at waits that double up to half an hour, until the node
  acknowledges it or it is older than `alert_max_age_hours`. A relay heard without the node's
  acknowledgement is reported as `relayed by another node, not acknowledged by !1a2b3c4d: it
  may or may not have arrived` and isn't sent again: the message is out on the mesh. When
  nothing was sent (no node attached, the program missing), the log says *not sent* and the
  alert waits. The program's documentation doesn't describe what it prints, so this reading is
  not yet verified on real nodes. An acknowledgement says that the node got the message, not
  that anyone read it, and an alert can fail to arrive at all.
- **The band's share.** A mesh is shared and slow, and in Europe's 868 MHz band a node may
  transmit 10% of any hour (the node itself stops at that). Wavescribe sends at most one
  message every `min_gap_s` and `daily_cap` messages in any 24 hours through each node attached
  to it, a message sent again included; outputs through the same node share them. Past the
  cap, alerts wait in the outbox until the oldest message is a day old, and are given up when
  older than `alert_max_age_hours`. The count goes on through a restart. Under *Settings →
  Connections* and *Health*, each mesh output says how many messages went in the last 24 hours
  and, once the cap is reached, `Daily cap reached: 20 of 20 messages in the last 24 h. Alerts
  wait; the next can go at 14:05.` The *Test* button keeps to the floor and the cap too.

| Field | Meaning |
|---|---|
| `node` | the node that gets the alerts: `!` and 8 hexadecimal digits, as the Meshtastic app shows it |
| `device` | the node attached to this machine: a serial port (`/dev/cu.usbserial-…`), a host name or address on the network, or empty to let the program find one on USB |
| `min_gap_s` | the floor between two messages: 120 s by default, 30 to 3600 |
| `daily_cap` | the most messages in any 24 hours: 20 by default, 1 to 200 |
| `timeout_s` | how long to wait for the acknowledgement: 120 s by default, 10 to 600 |
| `command` | the program, only ever Meshtastic's: `meshtastic` on the `PATH` by default, else in `~/.local/bin`, where pipx puts it; or a full path ending in `/meshtastic` (a virtual environment's, say). Any other program is refused, from the page, the API or `config/ui.toml` alike |

```toml
[[output]]
id = "pocket"
name = "pocket"
kind = "mesh"
node = "!1a2b3c4d"
device = "/dev/cu.usbserial-0001"
min_severity = "high"
min_gap_s = 120
daily_cap = 20
```

**Headers.** Each request is a `POST` with `Content-Type` (`application/json`,
`application/xml; charset=utf-8` for CAP, `text/plain; charset=utf-8` for text and one line),
`User-Agent: wavescribe/<version>`, `X-Wavescribe-Event` (`alert`, `utterance` or `batch`),
ntfy's `Title`, `Priority` and `Tags` for an `ntfy` output, the output's own `headers` (which
can replace any before), `X-Wavescribe-Delivery` on an alert, and the signature headers below
when a secret is set.

**Signatures.** With a secret, each request carries `X-Wavescribe-Timestamp` (Unix seconds)
and `X-Wavescribe-Signature: sha256=<hex>`, the HMAC-SHA256 of `"<timestamp>.<body>"` keyed
with the secret. To verify:

```python
import hashlib, hmac

expected = "sha256=" + hmac.new(secret, ts.encode() + b"." + body, hashlib.sha256).hexdigest()
ok = hmac.compare_digest(expected, request.headers["X-Wavescribe-Signature"])
```

Reject timestamps older than a few minutes, to stop replays. A later round of tries, or one
after a restart, is signed again with the time it is sent at.

The signature covers the body, not the headers. In `json` format an alert's delivery id is
in the body (`delivery_id`), so it is signed: dedupe on that one. In `cap` format the body's
`<identifier>` is the same on every try and signed too. In `text`, `chat` and `line` format the
id is in the `X-Wavescribe-Delivery` header only, which the signature doesn't cover.

## Many places, one central server

Each place runs Wavescribe on its own machine with its own antenna; one machine collects the
text. There are two ways to connect them.

**The central server pulls.** Use this when it can reach the places, on a LAN or a VPN. Add
a *remote station* on the central server, on the page under *Internet → Paste a link → Other
ways → Another Wavescribe* (**Connect**), or in its `stations.toml`:

```toml
[[station]]
id = "north-example"
name = "Radio Example (north node)"
language = "es"
translate_to = ["en", "fr"]
remote = "http://north-node.local:8765"
remote_station = "radio-example"
remote_token = "wst_…"      # if that node has feed tokens
privacy = "amateur"         # optional: handle its text at least this strictly
```

- The central server subscribes to the node's feed and catches up on the last hour the first
  time.
- After that it resumes after the last utterance it stored, going back a week at most. A node
  whose clock runs fast sends the last few minutes again, since their times were stored here
  as they arrived; what it sends again is recognised by its words and length and skipped.
- Within that week it catches up in full, reading 1,000 lines at a time, unless a page of
  them is larger than 32 MB: that page is left to the live stream, which replays at most 1,000
  lines each time it connects. Lines heard there in the last 12 minutes, by that node's clock,
  come by the live stream too, each once it is finished, translations included.
  The rules here read what it catches up on, but a line said an hour or more before it
  arrived raises only a low alert, which is never announced.
- On a lost connection it reconnects, backing off from 2 s to 60 s.
- The token goes only to the address it was given with. A change of a page station's address
  to another server (scheme, host or port) forgets its token, unless the same change gives a
  new one.
- A token added on the page is kept where only you can read it. One written into
  `stations.toml` is as private as that file: make it yours alone
  (`chmod 600 config/stations.toml`); `wavescribe doctor` warns while other accounts
  can read it.

**The places push.** Use this when they sit behind NAT. On the central server, make a token
with the `push` scope. On each place, add an output (Settings → **Connections** → **Webhooks
and live pushes** → **Push to a central Wavescribe** starts one, for you to give the address
and the token):

- URL: `http://central:8765/feed/v1/ingest`
- events: `utterance` (the central server runs its own rules; pushed alerts are ignored)
- batch: 5 s
- header: `Authorization: Bearer <that token>`

Each of a place's stations appears on the central server the first time it sends something, as
`<place>-<station>`, with `remote = "push"`. An id longer than 40 characters keeps the first 16
of the place's name and gets a short hash of both names, so two long names never share an id. A
push only writes into stations that pushes made, each only with the push token that made it: an
event whose id would land on any other station here is refused. A pushed station whose token
isn't known takes events from any push token: one pushed to an older version, which didn't keep
the token, and one whose token was revoked (revoking a push token frees the stations it made).
Such an event's privacy class holds for its own line only when it is stricter than the
station's, never looser (a line it says is private stays private on a station classed digital),
and the station's own class never changes. Only the token that made a
station gives it its class. One push token can make 25 stations, whatever name its batches give
their place; a pushed station whose token isn't known counts toward the 25 of every push token
whose batches give the place its id begins with. All pushed stations together are at most 100.
When anything is kept, a mixed batch included, the answer is 200 with the counts,
`{"accepted": n, "rejected": m}`, and the log says why events were refused. When nothing is kept
and some of it was for stations another push token made, it is 409 with the code `other_token`,
a sentence that says so and what to do (`error`), and the counts; when nothing is kept for other
reasons alone (values out of bounds, the caps), it is 200 with the counts. Events past a batch's
first 500 are counted as refused. Alerts, events with no text and events for a pushed station
that is switched off are skipped and counted in neither. When the push held test events (the
*Test* button), it is `{"accepted": 0, "rejected": m, "test": k}`, with `k` the test events that
would have been taken. Those pass the same checks as a real push, the station's owner and the
caps included, so a Test push into another token's station is refused with `other_token` too;
they make no station and store nothing. An event is refused whole if a value is out of bounds:
`t_start` older than 7 days or more than 10 minutes ahead of this machine's clock, `duration`
outside 0–600 s, text over 4,000 characters, a language that isn't a BCP-47 tag. A `t_start` up
to 10 minutes ahead is taken as a clock that runs fast and stored as the time the event arrived.

**Either way:**

- The central server stores, searches and answers questions over the text like its own, by the
  privacy class each station's events carry: radio that isn't broadcast is kept, quoted and
  passed on by the central server's own rules for that class.
- It runs **its own** rules on the source-language text. Translation stays off the alert path.
- It translates only into languages the text didn't arrive with, so the place can translate
  into the local language and the central server into its own.
- No audio crosses. Each event's `audio_url` points back at the place that kept it.
- A line can go on from the central server to another, with `via` saying where it has been
  (*Event format*). It never comes back to a machine it passed through, so places and central
  servers can push to each other both ways. A machine learns a station's path from its lines
  as they come, in memory: just after a restart, a line stored before it can come back once.

## Using Wavescribe from another program

- **Dashboards:** read `/feed/v1/events` (or poll `/feed/v1/utterances?since_id=`).
- **Automations:** point an output at your webhook endpoint (Home Assistant, Node-RED, n8n, a
  script). It receives the alert JSON above.
- **Monitoring:** scrape `/metrics`; health checks use `/healthz`.
- **Archiving:** fetch `/feed/v1/utterances?format=ndjson` by time range.
- **Going back to a day and time** in a station's text: `/api/history?at=` and
  `/api/v1/utterances/days`, below.
- **Summaries made earlier**, on a schedule or asked for: `/api/v1/digests`, below.

### The page's reads in the API

The page asks its questions, makes, cancels and reads aloud its summaries, and reads the days
a station has text on and the summaries kept, through the API for programs (`/api/v1`,
[API.md](API.md)); its own routes for them are gone. A reader on the local network needs no
token for the reads, questions and digests among these where the page's data needs none (*Who
can read what*): it is given what may leave this machine, and asks the model only with the
header and under `--allow-remote-ask`.

| The page's route, gone | The API's |
|---|---|
| `POST /api/ask` | `POST /api/v1/ask`: Server-Sent Events when sent `Accept: text/event-stream`, else the whole answer as JSON |
| `POST /api/digest` | `POST /api/v1/digest` |
| `POST /api/digest/<id>/cancel` | `POST /api/v1/digest/{id}/cancel` |
| `POST /api/digest/speak`, `POST /api/digest/speech/stop` | `POST /api/v1/digest/speak`, `POST /api/v1/digest/speech/stop` |
| `GET /api/history/days` | `GET /api/v1/utterances/days` |
| `GET /api/digest/past`, `GET /api/digest/past/<id>` | `GET /api/v1/digests` (the list under `digests`), `GET /api/v1/digests/{id}` |

The answers that hold what was said carry `"untrusted": true`: a question's (each event's
data, when streamed), a summary made, and the summaries kept. A cancel, reading aloud and its
stop, and the days answer hold none of it and carry no such field. Their refusals are JSON
with a `code` (API.md), except the plain-text 503 another machine gets past its limit on
connections, and the plain-text 421 every route gives a host name it doesn't know.

## Earlier: a station's text by day and time

The page reads these windows of a station's text through `GET /api/v1/utterances`
(`stations=<id>` with `before_id`, `around_id` or `at`; [API.md](API.md)). `/api/history` gives
them too: from this machine, or from another with what *Who can read what* says it needs. Each
answer is a list of lines in the shape of the page's live ones (as in `/api/state`'s `recent`),
oldest first.

| Request | Lines |
|---|---|
| `GET /api/history?station=<id>` | the latest 300 |
| `…&before_id=<segment id>` | the 300 before that line, to page back |
| `…&around_id=<segment id>` | a window around that line |
| `…&at=<seconds since 1970>` | a window around that moment |

`limit` takes fewer, 300 at most; a window is 50 lines unless `limit` says. `around_id` wins
over `at`, and both over `before_id`.

**A moment** (`at=1772491265`, decimals allowed) opens the window about the line said then: the
last one that started at or before it, or the first after it when the moment comes before
everything kept. About half the window is before that line, the line included, and the rest
after it, so a moment between two lines puts those two in the middle. Near either end of what
is kept, the other side fills the window: a moment after the last line gives the last lines. A
value that isn't a number of seconds (`at=x`, `at=-5`, `at=1e9`) is 400 with
`"code": "bad_at"`. Caught on the air (`station=caught.air`) takes `at` too.

**The days that have text:** `GET /api/v1/utterances/days?station=<id>&tz=<time zone>`
lists them, oldest first, each with when its first and last line started:

```json
{"station": "news-en", "tz": "Europe/Paris", "days": [
  {"date": "2026-03-02", "first": 1772431092.0, "last": 1772491265.0},
  {"date": "2026-03-03", "first": 1772493160.0, "last": 1772575051.0}]}
```

- **The time zone** is the reader's, by its IANA name, as a browser gives it
  (`Intl.DateTimeFormat().resolvedOptions().timeZone`), so the days are those the page shows,
  on the days the clocks change too, wherever the Wavescribe machine is. Without `tz` they are
  the Wavescribe machine's days, and `tz` is null in the answer. A name this machine doesn't
  know is 400 with `"code": "bad_tz"`.
- **Going to a day:** `at=<first>` opens it at its first line.
- A station with nothing kept has no days. A missing `station` is 400 with
  `"code": "bad_request"`, and `caught.air` with `"code": "bad_station"`. At most ten years are
  listed, the latest, and no day more than a day
  ahead of this machine's clock (a line dated far ahead by a wrong clock would push the rest
  out).
- **Cheap to ask:** two seeks in the store's index per day between the station's first and last
  line, never a pass over its lines.

Without the store (`serve --no-store`) there are no days, and `at` finds no lines. Another
machine gets days and lines only as it gets history: none of a station it doesn't see (radio
that stays here, a station deleted since), and none heard under a class that stays here, such
as words a station heard on amateur radio before it was moved to broadcast. A remote station's
text is read like any other station's.

## Past summaries

The summaries Wavescribe makes are kept, the newest 200, each no longer than the text it was
made from: those asked for (`POST /api/v1/digest`, the page's **Summary**, `wavescribe digest`,
the agent tools) and those on a schedule. They are read like the page's other data (*Who can
read what*):

| Request | Answer |
|---|---|
| `GET /api/v1/digests` | the summaries kept, newest first, 20 at a time, under `digests` |
| `…?limit=<n>&before_id=<id>` | `n` of them (1 to 200), older than `id`, to page back |
| `GET /api/v1/digests/{id}` | one, whole |

Each in the list:

```json
{"id": 41, "request_id": "5d0c2f9e-…", "made_at": 1772614803.52, "scheduled": true,
 "kind": "digest", "language": "fr", "stations": ["news-en", "radio-example"],
 "names": {"news-en": "News EN", "radio-example": "Radio Example"},
 "window": {"since": 1772611200, "until": 1772614800, "minutes": 60.0},
 "outcome": "points", "text": "- News EN: … [1]\n- Radio Example: … [2, 3]",
 "notice": "Written by the local model from 38 of 41 lines heard between 09:00 and 10:00; …",
 "counts": {"said": 41, "read": 38, "skipped": 2, "weak": 1, "calls": 1, "uncited": 0,
            "stations": {"news-en": 25, "radio-example": 16}, "kept_here": 0},
 "ai_generated": true, "model": "qwen3.5-9b"}
```

- `id`: its number here, for `before_id` and for fetching it; never given to another one.
- `request_id`: the `id` its answer carried (the asker's, or one made for it).
- `made_at`: when it was made, in seconds since 1970. `scheduled`: true for one made on a
  schedule, false for one asked for.
- `kind`, `language`, `stations`, `names`, `window`, `outcome`, `text`, `notice` and `counts`:
  as the answer to `POST /api/v1/digest` had them (`counts.weak`: the lines heard through hiss
  left out).
- `ai_generated`: true when an AI model wrote it, false when the model wasn't asked (as when
  nothing was said) and the words are Wavescribe's own; `model`: the id of the model that wrote
  it, or null. The answer to `POST /api/v1/digest` carries both too, and so does the `done`
  event of a question (`POST /api/v1/ask`), whose answer is always the model's.

One by its `id` is the whole answer as `POST /api/v1/digest` gave it, with `points`, `sources`,
`alerts`, `unread`, `model`, `timings`, `where` and `online` (where its model ran), `place`,
`place_words` and `leaves` (which of those, kept as it was when it was written: `built_in`,
`this_mac`, `own_computer` or `online`, its words, and whether it left this Mac), and the
four fields above (`id` is its number here, `request_id` the answer's id). One that isn't kept is 404 with `"code": "not_found"` and `"missing": "summary"`.

- **How long:** no longer than the text it was made from. A summary goes when the start of its
  window is older than the text kept (`--text-days`, or Settings → Storage and privacy on the
  page), or than its class's days when it carries words of radio kept only a few days, such as
  amateur radio. The newest 200 are kept at most.
- **Who sees which:** this machine sees them all. Another machine sees only those whose every
  station, and the stations of every alert they quote, it may read, and whose words were all
  heard under a class that may leave: the same as for the lines they were made from. A summary
  asked for on this machine about radio that stays here isn't listed there, nor fetched (404).
  Its alerts' actions say only `ok`, `not shown` or `failed`, as alerts do.
- **The last one asked** stays in memory as before, for **Read it aloud** (`POST
  /api/v1/digest/speak` takes the answer's `id`).

Without the store (`serve --no-store`) no summary can be made, and the list is empty.

## The user guides

The user guides come with Wavescribe, inside the package, and its own server serves them, so
they read with no internet. They are read like the page's other data (*Who can read what*), and
nothing can change them.

| Request | Answer |
|---|---|
| `GET /api/guides` | every guide, in reading order, without its text |
| `GET /api/guides/<id>` | one guide, with its Markdown |
| `GET /api/guides/<id>/<path>` | an image that guide shows, at its path relative to the guide |
| `GET /api/guides/video/<screen>.<mp4\|vtt\|jpg>` | a screen's short video, its captions or its still, when this version lists it and it is on this Mac (`GET /api/v1/guides/videos` lists them); whole, or one byte range when asked (`Range: bytes=…`, 206; one past the end, 416). Where reading needs a token, it goes in the Authorization header: a `?token=` in a video's address is refused (401), and the request log keeps no query of these addresses |

The ids are `getting-started`, `features`, `hardware`, `radio`, `terms`, `feed`, `commands`,
`models`, `licensing`, `agent-tools` and `api`. A packaged build may add a guide of its own to
the package; where it is there, it comes first. One guide in the list:

```json
{"id": "radio", "file": "RADIO.md", "audience": "starting",
 "title": "Radio: finding stations and listening to any frequency",
 "sections": [{"anchor": "your-first-receiver", "title": "Your first receiver", "level": 2},
              {"anchor": "achievements", "title": "Achievements", "level": 3}, …]}
```

- `audience`: `starting` for a person starting out (getting started, features, hardware,
  radio, terms), `developers` for one who builds on Wavescribe (feed, commands, models,
  licensing, agent tools, API). The list keeps its order; a reader can lead with the first
  group.
- `title`: the guide's first `#` heading. `sections`: each `##` (level 2) and `###` (level 3)
  heading as it reads, with the anchor GitHub gives it, so a link such as
  `RADIO.md#looking-around` names the same section.
- `GET /api/guides/<id>` adds `markdown`: the file as it is, in UTF-8. Links between guides stay
  as written.
- An image is served only when that guide shows it (`![…](path)` or `<img src>`): PNG, JPEG,
  GIF, SVG or WebP, from inside the guides' folder. A path with `..`, an absolute path, another
  type or an image the guide doesn't show is 404, and so is an unknown id:
  `{"error": "no such guide", "code": "not_found"}`.
- Only these guides are served, never another file beside them. Each is read once, and again
  only when it changes. An installed package has them in `wavescribe/docs/`; a Wavescribe
  folder reads them from `docs/`.

## Starting Wavescribe from another program

A program that starts `wavescribe serve` finds it, follows it and stops it this way.

**Start it** with `--port auto` (the first free port of 8765 to 8784; `auto:N` starts at N) and
`--parent-pid` set to the program's own pid, so `serve` stops when the program ends, however it
ends:

```sh
wavescribe serve --home ~/radio --port auto --parent-pid 4242 --ready-file /tmp/ws-ready.json
```

**Find it** in the ready file (`--ready-file`, by default `data/serve.json` in the home). It
appears once the page listens, while the models may still be loading, written whole (never half
a file), readable only by its owner:

```json
{"app": "wavescribe", "version": "0.1.0a1", "pid": 5120, "host": "127.0.0.1", "port": 8766,
 "url": "http://127.0.0.1:8766/", "home": "/Users/me/radio", "started": "2026-05-04T08:15:02Z"}
```

`url` is this machine's address, also under `--lan`. The file is removed when `serve` stops; one
left behind by a crash names a pid that no longer runs.

**Follow it** with `GET /api/hello` (no token, no header): the ready file's fields, and
`paused`, `stations`, `listening`, `ready`, `state`, `problem`, `downloads` and `notifier` as
they are now (`stations` is 0 in a new home, before the first one is added), and `mac_app`: true
when a packaged build started this server (it sets `WAVESCRIBE_APP=1`), so that build, not
`--lan`, decides whether other devices read along; and `microphone_question`, true while
something waits on the Mac's question about the microphone, which such a program asks then.
`/feed/v1/events?events=status` sends `paused`, `state`, `problem` and `downloads` every 10 s,
every 3 s while a model downloads, and at once when listening is paused or resumed, and when a
download starts, ends or fails.

`downloads` is the model downloads started on the page (or by a program, through the page's
routes), always there:

```json
"downloads": {"running": 2, "done_bytes": 1234, "total_bytes": 5678, "percent": 37.5,
              "failed": [{"model": "qwen3.5-9b", "error": "couldn't download Qwen3.5 9B: …"}]}
```

- `running`: the downloads under way; `done_bytes` and `total_bytes`: their bytes so far and in
  all (what an earlier download kept counts as done).
- `percent`: the running downloads' bytes so far over their total, to 0.1; null when none runs or
  no size is known.
- `failed`: the downloads that failed and haven't been started again or removed since, each with
  the sentence Settings → Languages shows. Another machine is told which, not why.
- With nothing running and nothing failed:
  `{"running": 0, "done_bytes": 0, "total_bytes": 0, "percent": null, "failed": []}`.

**Pause and resume it** with `POST /api/v1/pause` and `POST /api/v1/resume`, as the page does:
from this machine with the header `X-Wavescribe: 1`, or with a `control` token
([API.md](API.md#tokens)); the body is ignored. Both answer
`{"paused": true, "since": 1777882502.1, "resumes": ["news-en"]}` (`since` is null when not
paused; `resumes`, the stations resume starts again, is empty then), and asking twice changes
nothing. Pausing stops every station, band watch and remote station, what *Hear it* plays on
Radio and Internet, a receiver tuned by hand, a receiver's spectrum watch and a scan, and lets go
of every receiver; the models stay loaded, and the page, history, search and Ask keep working.
Stations started or stopped meanwhile are saved and take effect on resume, which starts again
what was running.
A pause isn't kept: the next `serve` starts as if there had been none. `/api/state` carries
`paused` and `paused_since`, and its `status` (as the page's `/api/events` status event;
the feed's status event doesn't carry it) also `resumes`; another
machine sees there only the stations it may read. From the Terminal, `wavescribe pause` and
`wavescribe resume` do the same to the `serve` running in their home
([COMMANDS.md](COMMANDS.md#wavescribe-pause)).

```sh
curl -X POST -H 'X-Wavescribe: 1' http://127.0.0.1:8766/api/v1/pause
curl -X POST -H "Authorization: Bearer $TOKEN" http://127.0.0.1:8766/api/v1/resume
```

**Stop it** with `POST /api/v1/stop` (exit code 0): from this machine with the header
`X-Wavescribe: 1`, not through a proxy unless it carries this machine's control key, or with
an admin token ([API.md](API.md)). It answers `{"stopping": true}`,
then stops as Ctrl-C stops it; the ready file is gone once it has. SIGTERM (exit code 143) and
ending the parent (exit code 0) stop it too. Each works when nobody reads serve's output any
more; the log, `data/logs/wavescribe.jsonl`, keeps everything.
Exit codes 2, 3 and 4 mean it didn't start: a file or an option it can't use, another
Wavescribe on the same home, a fixed `--port` another program has
([COMMANDS.md](COMMANDS.md#exit-codes)).

### Showing the notifications in another program

A program on the Wavescribe machine, such as an app around it, can show the alerts'
notifications in Wavescribe's place. It asks for them on the live feed:

```sh
curl -N -H 'X-Wavescribe: 1' 'http://127.0.0.1:8766/feed/v1/events?events=alert,status,notify'
```

- **Only from this machine**, with the header `X-Wavescribe: 1`, not through a proxy unless
  the request carries this machine's control key. A request
  for `notify` from anywhere else, or without the header, is refused whole: 403 with
  `{"error": …, "code": "notify_here_only"}`.
- **The newest stream that asks holds them**; a stream holds them until it closes. While one
  does, `notifier` is `app` in `/api/hello` and in the status event, and every notification
  Wavescribe would post (an alert, a reminder, a station back, a digest, a test) goes to that
  stream as a `notify` event instead:

  ```json
  {"type": "notify", "id": "8c4b2e0a-5f1d-4c7e-9a43-2d6f0b1e7c55", "kind": "alert",
   "alert_id": 12, "severity": "critical", "rule": "water",
   "title": "CRITICAL · water · Radio Example", "body": "Water will be cut tomorrow …",
   "sound": "valve-critical", "page_url": "http://localhost:8766/#/alert/12"}
  ```

  - `kind`: `alert`, `digest` or `test` (`POST /api/v1/notify/test`, from this machine with the
    header, sends one, sounding as a high alert does, and answers `{"shown_by": …}`, with
    `"logged_only": true` and `why` where this machine can't show notifications and only writes
    them to the log).
  - `alert_id`, `severity`, `rule`: the alert's, null for the other kinds.
  - `title`, `body`: what Wavescribe would show.
  - `sound`: null for none, `system` for the program's own notification sound, or one of
    Wavescribe's sounds: `valve-high`, `valve-critical`, `wood-high`, `wood-critical`. They are
    in the package, `wavescribe/alerts/sounds/<name>.wav`, and as `<name>.caf` (the same
    samples in Apple's Core Audio Format); `GET /api/sounds/<name>.wav` serves the WAV on this
    machine. The *Alert sound* setting and the severity choose it; *medium* and below,
    digests, and a station back have none. A program that hasn't a sound by that name plays
    its `system` sound.
  - `page_url`: the page on this machine open at the alert, always on `localhost` (null for
    the other kinds).
- **The program answers** for each one, from this machine with the header:
  `POST /api/notify/<id>/shown` once it showed it, or `POST /api/notify/<id>/failed`, with
  `{"why": "…"}` if it likes, when it can't: Wavescribe then posts it itself at once. Both
  answer 204. With no answer within 10 seconds, Wavescribe posts it itself and logs
  `notify_fallback`. An answer after that is 409 (`"code": "late"`, with `shown_by`), and one
  for an id it never sent is 404. So a notification is shown once, by the program or by
  Wavescribe. An alert's other actions don't wait for the answer: its voice speaks meanwhile,
  and the alert's delivery is judged once the notification is settled.
- Whatever waits for an answer when Wavescribe stops is posted by Wavescribe before it ends,
  and so is one queued for a stream that closed before it was sent.
- Each alert's delivery keeps who showed its notification, `"shown_by": "app"` or `"server"`
  among its `actions`, and the log says it as `notify` with `by`.
- A stream from this machine with `X-Wavescribe: 1` and `X-Wavescribe-Notify: refused` says the
  person turned the program's notifications off: while it is open and no stream holds them,
  Wavescribe posts none and plays no sound, `notifier` is `none`, a delivery keeps
  `"shown_by": "nobody"` with `"notify": "not shown: Notifications are turned off for
  Wavescribe in System Settings"`, and `POST /api/v1/notify/test` answers `{"shown_by": "nobody",
  "why": …}`. That is the person's choice, not a failure: the alert's status is judged by its
  other actions (notify and log alone read `logged`), it isn't tried again as unreached, and
  Settings → Health says that notifications are off.
- Elsewhere on this machine, `GET /api/v1/health` (Settings → Health) carries `notifier`
  too.

## Hearing an address before adding it

The page's **Hear it** plays an internet address before anyone adds it as a station, through
`POST /api/v1/hear` ([API.md](API.md)). A program does the same with a control token:

```sh
curl -X POST -H "Authorization: Bearer $TOKEN" -H 'Content-Type: application/json' \
  -d '{"url": "https://radio.example.test/live.mp3", "name": "Radio Example"}' \
  http://127.0.0.1:8766/api/v1/hear
```

```json
{"trial": {"id": "trial.3f9c0a1b", "url": "https://radio.example.test/live.mp3",
           "name": "Radio Example", "from": "internet", "written": false,
           "audio_url": "/audio/trial.3f9c0a1b.pcm", "state": "starting", "stopped": null,
           "error": null, "started": 1777882502.1, "listeners": 0},
 "replaced": null}
```

- **What it takes:** `url`, http:// or https:// only; anything else is 400 with the sentence
  **Check** gives (`POST /api/v1/probe`). `name` is optional; without it the trial is called
  by the address's host (`radio.example.test`, without `www.`).
- **How it plays:** Wavescribe decodes the address with ffmpeg, with the same command and
  options as a station's, and the page's player plays `audio_url`: raw 16-bit mono PCM at
  16 kHz, as `/audio/<station>.pcm`. So HLS, a playlist ffmpeg reads and any codec it knows play
  the same in every browser.
- **Nothing is kept:** `from` is always `internet` and `written` always false. Nothing of it is
  written down, stored, transcribed or checked for alerts. It isn't a station: the stations
  list, the feed and other devices never see it.
- `state`: `starting` until its first audio, then `playing`, then `stopped`.
- `stopped`: why it stopped, else null:
  - `unheard`: nobody listened to `audio_url` for 5 s, before the first listener came or after
    the last left;
  - `ended`: the address ended after it played;
  - `failed`: it never played;
  - `replaced`: a newer trial took its place;
  - `paused`: listening was paused.
- `error`: why it ended or failed, in a sentence; null otherwise. For an address that never
  played, Wavescribe asks the probe, so the sentence is the one **Check** gives for it
  (`POST /api/v1/probe`). A failure is logged once, as `trial_failed`.
- `started`: when it started (seconds since 1970); `listeners`: the players on `audio_url` now.
- **Two at most:** a third replaces the oldest one nobody listens to, else the oldest, and
  `replaced` names it (null otherwise). Asking again for an address that plays gives that
  trial, and starts no second ffmpeg.
- **What plays:** `GET /api/v1/hear` lists them, oldest first, as `{"trials": […]}`: those
  that play, and up to four that stopped, to say why. `GET /api/v1/hear/<id>` gives one as
  `{"trial": …}`, and 404 once it is forgotten. The page's status event carries the same list as
  `trials`, on this machine only.
- **Stopping one:** `DELETE /api/v1/hear/<id>` stops it and forgets it. It answers
  `{"trial": null}` once its ffmpeg has ended. Every trial also stops when listening pauses (a
  `POST` is then 409 with `"code": "paused"`) and when `serve` stops.
- **Add as a station** is the ordinary way to add one: `POST /api/v1/stations` with the address
  as `stream`. A trial of the same address never stands in its way.
- **Other devices:** `/api/v1/hear` asks them for a token, as every control of the API.
  `/audio/<trial id>.pcm` is 404, as the ear's `/audio/ear.pcm` is: what plays by hand stays on
  this machine.
