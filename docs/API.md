# The API for programs and agents

`/api/v1` is Wavescribe's HTTP API for other programs, scripts and AI agents. It runs on the
same server as the page (`wavescribe serve`) and does what the page does through the same code,
with a token that says what the program may do.

Every route is declared once, in one table (`src/wavescribe/web/v1/`). That table also checks
each request against the route's schema, and the API's description
([openapi.json](openapi.json)) is made from it. A test holds it to the page: each of the page's own
routes is either covered by a route here, or listed with the reason it isn't
([What the API doesn't do yet](#what-the-api-doesnt-do-yet)).

- [Tokens](#tokens)
- [Making a request](#making-a-request)
- [Routes](#routes)
- [Refusals](#refusals)
- [Limits](#limits)
- [What a token sees](#what-a-token-sees)
- [Confirming a kind of radio](#confirming-a-kind-of-radio)
- [The first run](#the-first-run)
- [The terms of use](#the-terms-of-use)
- [Accepting a licence](#accepting-a-licence)
- [Tokens that make tokens](#tokens-that-make-tokens)
- [The audit line](#the-audit-line)
- [Security notes](#security-notes)
- [What the page uses that isn't the API](#what-the-page-uses-that-isnt-the-api)
- [What the API doesn't do yet](#what-the-api-doesnt-do-yet)

## Tokens

Every request carries a token, also from the Wavescribe machine itself, but the page's own: a
request from the Wavescribe machine, not through a proxy unless it carries the control key
(`wavescribe token`, the agent tools), that sends the page's header `X-Wavescribe: 1` and no
token is the person at the page, and is given what an `admin` token made with `--all-kept` is
([Limits](#limits) says how it is counted). A request that
carries a token is judged by that token, also from the Wavescribe machine.

Where the page's reads need no token (on the Wavescribe machine, under `serve --lan` from the
network, and through a proxy only with `serve --public-read`), a request with no token reads along:
on the routes that give what was said (`GET /api/v1/`, `/utterances`, `/utterances/days`,
`/search`, `/alerts`, `/alerts/{id}`, `/digests` and `/digests/{id}`) it is given what a `read`
token used from another machine is, and it asks a question, or asks for or cancels a digest
(`POST /api/v1/ask`, `/digest`, `/digest/{id}/cancel`), only with the page's header and, from
another machine, `serve --allow-remote-ask` (without it, 403 `remote_ask_off`, as for a token's question or digest; a token cancels a digest from another machine without it).
Every other route asks it for a token.

A token has one or more scopes:

| Scope | What it may do |
|---|---|
| `read` | read: what was said, a search, a question to the local model, the alerts, the live events, the stations and how listening stands, the settings, models and rules, the frequencies the scans found and what band watches caught, the catalogue of antennas and what an antenna would give |
| `control` | what `read` may, and add, change, start, stop and delete stations, pause and resume, find stations (what fetches an address), read the machine's health, run the receivers and antennas (spectrum, waterfall, scans, looking around, tuning, hearing by hand) and follow scans as events |
| `admin` | what `control` may, and change the settings: confirm a kind of radio or take a confirmation back, what is kept of each kind of radio and the region, accept a model's licence, download and remove models, alert rules and delivery, digests, outputs and webhooks, how long things are kept, and `read`, `control` and `push` tokens; and stop this Wavescribe |
| `push` | only send events to `/feed/v1/ingest` ([FEED.md](FEED.md)); no route here |

Two choices are made with the token:

- **All kept** (`--all-kept`): on the Wavescribe machine, the token reads everything that is
  kept, radio that stays on this machine included, as the page does. Without it, and always from
  another machine, a token reads only what may leave this machine
  ([What a token sees](#what-a-token-sees)).
- **From other machines** (`--remote`): a `control` or `admin` token works only from the
  Wavescribe machine itself, and never through a proxy, unless this is chosen. Anyone who holds
  such a token and reaches the server can then change what Wavescribe does: choose it only for a
  machine you trust, on a network you trust.

Make a token on the Wavescribe machine, in the folder Wavescribe runs in, while it runs
([COMMANDS.md](COMMANDS.md#wavescribe-token)):

```sh
uv run wavescribe token make --scope control --label "my agent" --out ~/.wavescribe-agent.token
uv run wavescribe token list
uv run wavescribe token revoke 3f9c0a1b
```

`--out` writes the token to a file only you can read (mode 0600) instead of printing it. Only a
hash of each token is kept, in `config/ui.toml`. The page's *Settings → Connections → For other
programs → Access codes* makes `read` and `push` tokens and revokes any.

## Making a request

Send the token as `Authorization: Bearer <token>`. A token in the URL isn't taken. Bodies are
JSON.

```sh
TOKEN=$(cat ~/.wavescribe-agent.token)
curl -s -H "Authorization: Bearer $TOKEN" http://localhost:8765/api/v1/status
curl -s -H "Authorization: Bearer $TOKEN" http://localhost:8765/api/v1/stations
curl -s -X POST -H "Authorization: Bearer $TOKEN" http://localhost:8765/api/v1/stations/news/stop
curl -s -X POST -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
     -d '{"name": "Talk", "stream": "https://example.org/talk.mp3", "language": "fr"}' \
     http://localhost:8765/api/v1/stations
```

`GET /api/v1/` says which token the request came with, its scopes, what they let it do
(`grants`: `read`, `control`, `admin`, `push`), and whether the request counts as this machine's
(`here`).

From the command line, `wavescribe api` makes each route a command, with the token from a file
([COMMANDS.md](COMMANDS.md#wavescribe-api)):

```sh
uv run wavescribe api --token-file ~/.wavescribe-agent.token list-stations
```

`GET /api/v1/openapi.json` is the API's description (OpenAPI 3.1), made from the route table and
needing no token: each operation's name (`operationId`), the scope it needs (`x-scope`), its
parameters, body and answer as JSON Schema, an example, its refusal codes (`x-refusals`),
whether it is one of the common operations an AI agent gets as a tool of its own by default
(`x-core`), and, for one whose answer may take longer than the usual 200 seconds, how long it
may take at most (`x-wait-s`), which `wavescribe api` and `wavescribe mcp` wait for.
[openapi.json](openapi.json) in this folder is the same document.

For an AI agent, `wavescribe mcp` offers these operations as Model Context Protocol tools, those
the token may use ([AGENT_TOOLS.md](AGENT_TOOLS.md#1-mcp-tools-your-agent-can-call)).

## Routes

In the first column, a method written alone belongs to the path after it (at the end of the
cell, to the one before), and a path written short (`…/undo`, `/stop`) is beside the one before,
with its method.

| Route | Scope | What it does |
|---|---|---|
| `GET /api/v1/` | read | the API's version and the token used |
| `GET /api/v1/openapi.json` | none | the API's description |
| `GET /api/v1/hello` | none | where this Wavescribe is and how it stands, for a program that started it or watches it: the [ready file](FEED.md#starting-wavescribe-from-another-program)'s fields with `paused`, `stations`, `listening`, `ready`, `state`, `problem`, `downloads`, `mac_app`, `notifier` and `microphone_question` (something waits on the Mac's question about the microphone: a test of the sound, or a station on an input starting, which is when the Mac app asks it); to another machine, without `pid`, `home`, `notifier`, `microphone_question`, or why a download failed |
| `POST /api/v1/notify/test` | none | a test notification, sounding as a high alert does, shown as a real one would be: `{"shown_by": "app" \| "server" \| "nobody"}`, with `why` while they are turned off, and `logged_only` with `why` where this machine only writes them to the log. Only from this machine with `X-Wavescribe: 1`, not through a proxy unless the request carries this machine's control key (403 `notify_here_only`); 409 `no_notifier` where this run shows no notifications |
| `POST /api/v1/notify/{id}/{answer}` | none | a program on this machine that took the notifications over says what became of one: `shown`, or `failed` with `{"why": …}` (Wavescribe then posts it itself). It answers `{"shown_by": "app" \| "server"}`. Only from this machine with `X-Wavescribe: 1`, not through a proxy unless the request carries this machine's control key (403 `notify_here_only`); an id never sent is 404 `not_found`; one settled already is 409 `late`, with `shown_by`; 409 `no_notifier` where this run shows no notifications |
| `GET /api/v1/status` | read | how listening stands: `state` (`listening`, `paused`, `loading`, `problem`), `problem` (the sentence, with what to do: a station down, a model that couldn't be loaded and when it is tried again, receivers waiting, the disk too full to keep what is heard, or a file of yours that couldn't be read as it started), `paused`, `ready`, `stations` (those the token sees), `listening` |
| `GET /api/v1/health` | control | the machine's health, as the page's Health shows it, with `damaged_files`: each file that couldn't be read as it started (`file`, `name` (the file in words: "the settings file"), `said`, `by_hand`, `copy` where one Wavescribe writes was set aside, and `asks_again`: what starting it afresh asks again, from `setup`, `terms`, `confirmations` and `licences`, empty for the rest); `store_off`, why nothing is kept on this run and how to have it kept (null: it is); and `store.retention.audio_off`, why recording can't be switched on and how to have it (null: it can); in `pipeline`, `dropped_why` (work dropped since the start by stage and why: `full` and `stale` lost to load, the rest not, such as `declined`) and, per station in `lag`, `wait_p50`/`wait_p95` (seconds from the hand-over to be written to its text, the part that grows with load) |
| `GET /api/v1/stations` | read | the stations of the kinds of radio the token is given ([below](#what-a-token-sees)), each as the page lists it, and `defaults`: what a new one is made from (its `language` where the stations file gives one, the home's `translate_to` and `translate_state`) |
| `GET /api/v1/stations/{id}` | read | one station |
| `POST /api/v1/stations` | control | add a station: the fields of a station in stations.toml, each described in `GET /api/v1/openapi.json`, and `start`. Radio on any receiver is always saved: one no receiver hears now waits (`waiting_why`); `receiver` is the receiver writing it (`id`, `center_mhz`, `moved`; `center_mhz` left out for a kind of radio the token may not be given, [below](#what-a-token-sees)), null while it waits or isn't started; on a receiver lent elsewhere whose window hears it, the loan is kept as its place (`loan_kept`). A station on a sound input ([below](#sound-inputs)) takes `input` and is always saved, plugged in or not; its `via` left out and taken as a microphone for being unsure, `guess` says so (null otherwise); a second station on one input is refused, `input_taken`; one said to be a cable that sounds like a microphone, `microphone_guessed`; a station's `input` is given only on this computer (from elsewhere, `inputs_here_only`), here and in a change |
| `POST /api/v1/stations/{id}` | control | change a station: the fields given change, and null takes one back (to what stations.toml says, or none); `remote`, `remote_station`, `remote_token` and `mw_khz` change only on a station added here, not one from stations.toml. One that starts again on a new address while its old one still lets go says so (code `stopping`), the change kept, and starts by itself once it has |
| `DELETE /api/v1/stations/{id}` | control | delete a station added on the page or through the API; what it wrote stays until *How long it's kept* removes it; one from the stations file: 409, `from_file` (edit that file, or switch it off) |
| `POST /api/v1/stations/{id}/start` | control | start it; `listen_only` for this run only. A radio station that waits once started says why (`running` false, `waiting`, `waiting_why`); one whose receiver a scan, a check or being set aside has is refused with those words (codes `held`, `set_aside`), nothing changed; a receiver lent elsewhere whose window hears it keeps the loan as its place (`loan_kept`), one the station needs otherwise is given back first; a receiver that moved for it says where it is now (`receiver`: `id`, `center_mhz`, `moved`; `center_mhz` left out for a kind of radio the token may not be given, [below](#what-a-token-sees)); a station stopped a moment ago whose source still lets go is refused (code `stopping`) and starts by itself once it has |
| `POST /api/v1/stations/{id}/stop` | control | stop it |
| `GET /api/v1/inputs` | admin | this machine's sound inputs, only to the page and admin tokens used on this computer (their names say what is plugged in here; from elsewhere, `inputs_here_only`) ([below](#sound-inputs)): each with its `id`, `key`, `name`, `via` (microphone or cable, a guess), `cable` (who may say it is a cable: `line`, a line input, one already; `yours`, unsure, so the person adding it may; `admin`, it sounds like a microphone, so only `POST /api/v1/stations/{id}/microphone` with `cable`, refused `file_says_microphone` where the stations file says microphone), `transport` and the `station` that hears it; `recording`, whether the system lets this record (`allowed`, `ask`, `refused`), read, never asked; and `says`, what the person is told before choosing, as the server says it: `room` beside a microphone, `cable` before one is counted as a cable |
| `POST /api/v1/stations/{id}/microphone` | admin | on this computer only (`inputs_here_only`, as listing the inputs): let what a station on a microphone writes down leave this machine (`{"leaves": true}`), or keep it here (`false`, as it is until this is given): the station as it is then, and `warning`, the sentence the person is told when letting it out. Only this call changes it; a station's change refuses it. With `"cable": true` (and `leaves` true), an input that sounds like a microphone counts as a cable: its sound kept and played, its words going by its kind, with `warning` saying so; `leaves` false counts it as a microphone again. A station not heard through a microphone is refused, `not_microphone`; waits for the terms of use |
| `POST /api/v1/inputs/{id}/test` | admin | on this computer only (`inputs_here_only`, as listing them): listen to an input for 10 seconds and say how loud it is (`level`: `silent`, `low`, `good` or `loud`, `level_db`, `says`) and what was said in it (`heard`, [below](#sound-inputs)); nothing heard is kept. Optional `language` (BCP-47; one that isn't is refused, 400 `bad_language`), else the language of the station on it. One test at a time: another meanwhile is refused, `test_busy`, with nothing recorded, as is one while listening is paused, `paused`. Refused while the system asks the person whether this may record, `microphone_ask`, or after they said no, `microphone_refused`, each with what to do; run as the background service, where the question can't be shown, nothing is recorded while it is unanswered, `microphone_unanswered`; when the input goes away meanwhile, `input_gone`; waits for the terms of use |
| `POST /api/v1/stations/{id}/confirm` | admin | confirm that you may listen to its kind of radio (`switch_on`; `follow_region`, the kind as shown, for a station a change of region kept as a stricter kind: `region_changed`, 409, where it has no longer that kind to follow); for the kind, as below ([below](#confirming-a-kind-of-radio)) |
| `POST /api/v1/pause`, `POST /api/v1/resume` | control | pause and resume all listening; resumed by anyone but the page or an admin token on this computer, a station on a microphone kept here stays stopped |
| `POST /api/v1/stop` | admin | stop this Wavescribe, as Ctrl-C stops it: it answers `{"stopping": true}` first, then every station, receiver and download stops, what it keeps is closed, and it exits with code 0 (asked again while it stops, it answers the same). With no token, the page on this machine may ([Tokens](#tokens)); `wavescribe stop` asks it so. A background service it stopped starts again at the next login, or with `service install` |
| `GET /api/v1/utterances` | read | what was said: the last hour, or `since` and `until` (seconds since 1970), or after a line (`since_id`); `stations` and `limit` (at most 10,000; 500 by default) narrow it, and `langs` chooses the translations each line comes with; oldest first. Or a window of one station's lines (`stations=<id>`, code `bad_station` otherwise), one at a time and without `since`, `until` or `since_id`: just before a line (`before_id`; 300 by default), about a line (`around_id`) or about the line said at a moment (`at`, seconds since 1970; 50 by default about a line), at most 300. `stations=caught.air`, on its own, reads Caught on the air: what was caught on the air and isn't added as a station, its newest lines or a window. Each line says where it was heard (`freq_hz`, `label`, `band`, `channel`: null where there is none, as for a stream, and so where the token may not be told it, [below](#the-radios-instruments)) and, always, whether it was caught on the air (`caught`), the rules it matched (`hits`: each rule as saved, its severity, where its words are in `text` and the alert it raised, left out where the token isn't given that alert, so a hit never names one `GET /alerts/{id}` answers 404 for) and whether its sound is kept here (`audio`, whether or not `audio_url` can say where); so do search's |
| `GET /api/v1/utterances/days?station=…` | read | the days a station has text on, oldest first (`date`, and its `first` and `last` line), as days fall in `tz` (a time zone's name; this machine's when left out; code `bad_tz` for one it doesn't know); at most the latest 3,660, none more than a day ahead of its clock; a station whose lines the token isn't given has none |
| `GET /api/v1/search?q=…` | read | search what was said, in its own words and in translation, newest first; `station`, `limit` |
| `POST /api/v1/ask` | read | ask the local model about what was said: `{"question": "…", "history": [[question, answer], …], "about": "said"}`; the answer comes whole, with the lines it quotes (`sources`), `ai_generated: true` and `model`, the model that wrote it; sent `Accept: text/event-stream`, it comes as Server-Sent Events while the model writes it: `waiting` until it begins, `plan`, `sources`, the words as written (`text`), then `done` (with `model`) or `error` (with `code`, `timeout` after 180 s) |
| `GET /api/v1/alerts` | read | the recent alerts, newest first, each with the lines just before it; `since`, `langs`. Each says how its delivery went (`delivered_at`, and `actions`: to an `admin` token that reads everything kept here, as the page's own, why an action failed and who showed the notification; to any other, only `ok`, `failed` or `not shown`, and never an address, since outputs aren't actions), the alert it was announced with (`covered_by`, where the token is given that one), where the words that matched are (`spans`, `exact_words`: with its words, and left out where they may not leave this machine) and where a model judged it (`place`, `place_words`, `leaves`: left out where none had a part in it) |
| `GET /api/v1/alerts/{id}` | read | one alert, by its number, as the list gives it, also one older than the list holds; `langs`; 404 `not_found` for one the token isn't given, as for a number no alert has |
| `GET /api/v1/events` | read | live events ([below](#live-events)) |
| `POST /api/v1/digest` | read | a summary by the local model of what stations said over a while (`kind: "digest"`, `minutes` or `since`, `until`) or are on about now (`kind: "now"`), in `language`, with `ai_generated` and `model` (below); `speak: true` also reads it aloud here (control) |
| `POST /api/v1/digest/{id}/cancel` | read | cancel a digest being made, by the `id` you gave it |
| `GET /api/v1/digests`, `GET /api/v1/digests/{id}` | read | the summaries kept, newest first (`limit`, `before_id`), or one, each with `ai_generated` and `model`; an alert in one that the token isn't given is left out of its `alerts`, never a null in its place |
| `POST /api/v1/digest/speak`, `POST /api/v1/digest/speech/stop` | control | read aloud here a digest already made (`id`), or stop; from the Wavescribe machine only (403 `here_only`) |
| `POST /api/v1/stations/{id}/translate-later` | control | translate the station's stored lines that have no translation, behind live work: `since`, `until` (the last 24 hours by default), `limit` (500); refused with `nothing_untranslated`, `no_languages`, `no_translator` or `too_many` |
| `GET /api/v1/translate-later`, `DELETE /api/v1/translate-later/{id}` | read, control | the requests to translate later, with their progress (`state`, `total`, `done`, `message`); stop one after the line under way |

The settings, each as the page shows and changes it (the answers have the page's fields, which
can change with the page):

| Route | Scope | What it does |
|---|---|---|
| `GET /api/v1/node`, `POST` | read, admin | this Wavescribe's name and the address other machines reach its page at |
| `POST /api/v1/retention` | admin | how long text and audio are kept: `text_days` (a number of days more than 0, or `"keep"`: no age limit), `audio_days` (a number of days more than 0, or `"never"`: speech audio is not recorded), `audio_max_gb` (in GB as Finder counts them, more than 0); `0` days or a cap of `0` is refused, so that a number never means something else; one left out or `null` stays as it is; answers give them the same way (`audio_days` `null`: this run records no speech audio, as `audio_off` says); what is older goes at the next pruning and can't be brought back |
| `GET /api/v1/home-language`, `POST` | read, admin | the home's languages: `{"translate_to": ["de"]}`, or `[]` for the original words only; a tag in the list that isn't BCP-47 is refused with 400 `bad_language` (field `translate_to`), and what isn't a list, or a list of more than 12, with 400 `bad_request` |
| `GET /api/v1/models` | read | the models: each job's chain, what is downloaded (and, as `damaged`, what was downloaded but isn't whole on disk any more), licences, downloads |
| `GET /api/v1/models/plan?want=…&languages=…` | read | what to download for what you want on this Mac; downloads nothing ([The model plan](#the-model-plan)) |
| `POST /api/v1/models/chain` | admin | the order a job tries its models in |
| `POST /api/v1/models/{id}/fetch`, `/stop` | admin | download a model from where its makers publish it (409, `no_room`, when the disk has no room for it), or stop its download (409, `not_downloading`, when nothing of it is downloading); an id `GET /api/v1/models` doesn't list: 404, `not_found` |
| `GET /api/v1/models/{id}/remove`, `POST` | read, admin | what removing a model frees, and remove it; a model of your own isn't removed here (409, `own_model`, on both); nor one a running station or the translator uses (409, `in_use`, with the `stations`), one being downloaded (409, `downloading`) or one not on this disk (409, `not_installed`); the `GET` gives `on_disk`, and why it can't go now as `refusal` and its `code`; an id `GET /api/v1/models` doesn't list: 404, `not_found` |
| `POST /api/v1/models/{id}/accept` | admin | accept its licence ([below](#accepting-a-licence)); an id `GET /api/v1/models` doesn't list: 404, `not_found` |
| `GET /api/v1/jobs` | read | where the assistant's jobs run, in words (`place`), the model and how it fares; the address and the key's last characters with an admin token only ([below](#where-the-assistant-runs)) |
| `POST /api/v1/jobs/{job}` | admin | set where a job runs: `source`, and `address` and `model` for a program or a service; a source never taken (an address that isn't https without `plain_http`, say) is 400, `bad_source` |
| `POST /api/v1/jobs/{job}/test` | control | one small request, holding no radio text, to where it runs |
| `POST /api/v1/programs/look` | control | the model programs answering on this Mac now (`127.0.0.1` and `::1` only) |
| `POST /api/v1/jobs/{job}/key`, `DELETE` | admin | keep the key for where it runs (write-only), or forget it |
| `POST /api/v1/online/{cls}` | admin | whether a kind of radio (`amateur`, `utility`, `private`, `digital`) may go to a model online: `{"on": true}`; broadcast always may (409, `fixed`); another word: 404, `not_found` |
| `GET /api/v1/recheck`, `POST` | read, admin | Whisper's second listen to lines heard in another language: `{"on": false}` switches it off |
| `GET /api/v1/catalog/models?q=…` | control | search the model hub (reaches the network) |
| `POST /api/v1/catalog/models` | admin | add a model a search found to its job's chain |
| `GET /api/v1/rules`, `POST` | read, admin | the alert rules and how alerts are delivered, with `alerts_off`: why alerts are off on this run and how to have them (null: they are on); add or change a rule (alerts.toml's `[[rule]]` fields) |
| `DELETE /api/v1/rules/{id}`, `POST /api/v1/rules/{id}/enable` | admin | delete a rule (its alerts stay), switch it on or off (`on`) |
| `POST /api/v1/rules/{id}/mute` | admin | mute a rule: `{"for": "hour"}`, `"tomorrow"` or `"until_unmuted"`; `null` switches it back on. Its alerts are kept and listed as muted, and nothing of them is announced or sent; an id that names no rule: 404, `not_found` |
| `POST /api/v1/rules/try` | read | the rules a text would match, without an alert |
| `POST /api/v1/rules/suggest` | control | words to add to a rule in other languages, from the local model: the first 30 words and 12 languages are asked about, never refused for more |
| `POST /api/v1/alerts/settings` | admin | how alerts are delivered: `delivery`, `actions`, `speak`, `sound` |
| `GET /api/v1/digest/schedule`, `POST`, `DELETE` | read, admin, admin | digests on a schedule; `DELETE` goes back to alerts.toml's |
| `GET /api/v1/outputs`, `POST` | admin | outputs and webhooks (a URL can hold a secret, so reading them is admin's too); `POST` without an `id` adds one, its id made from its `name` (409 when an output has that id), with an `id` changes that one |
| `DELETE /api/v1/outputs/{id}`, `POST /api/v1/outputs/{id}/test` | admin | delete one; send it a test event |
| `GET /api/v1/deliveries` | admin | what the outputs sent lately; `output` |
| `GET`, `POST /api/v1/tokens`, `DELETE /api/v1/tokens/{id}` | admin | the tokens (never their secrets); make or revoke a `read`, `control` or `push` token, and an `admin` one from `wavescribe token` on the Wavescribe machine ([below](#tokens-that-make-tokens)); the page revokes any ([below](#tokens-that-make-tokens)); revoking a push token frees the stations it made, which go on taking events that never change their class ([FEED.md](FEED.md#many-places-one-central-server)) |

Finding internet stations, as *Add a station* does:

| Route | Scope | What it does |
|---|---|---|
| `POST /api/v1/probe` | control | check an address: what it carries; `detect` names the language from 20 s of it |
| `POST /api/v1/playlist` | control | the addresses in a playlist (`text`, as long as a request body allows, or `url`), the first 500 |
| `GET /api/v1/catalog/stations` | read | search the station catalogue kept here; `online=true` asks the online directory (control) |
| `POST /api/v1/catalog/stations/refresh` | control | fetch the catalogue again |
| `POST /api/v1/remote/probe` | control | another Wavescribe's stations (`url`, and its `token` if it asks for one) |
| `GET`, `POST /api/v1/hear`, `GET`, `DELETE /api/v1/hear/{id}` | control | the addresses being heard before anyone keeps them; hear one on the page's player (nothing transcribed or written), or stop |

What FM stations on a radio receiver send about themselves (RDS), marked untrusted:

| Route | Scope | What it does |
|---|---|---|
| `GET /api/v1/rds` | read | what each running FM station sends about itself (RDS): name, programme type, traffic flags, radiotext with its RadioText Plus tags, clock and the rest ([RADIO.md](RADIO.md#what-an-fm-station-sends-about-itself-rds)) |
| `GET /api/v1/stations/{id}/rds` | read | one station's RDS; `rds` is null when it sends none |
| `GET /api/v1/rds/changes` | read | what the stations' RDS said as it changed, oldest first: `after` (a change's `id`), `stations`, `limit` (at most 1,000; 100 by default), and `latest`, the last change's `id` |

The radio, as the Radio tab and the receivers do:

| Route | Scope | What it does |
|---|---|---|
| `GET /api/v1/receivers` | control | the receivers: where each is tuned, whether it runs, its stations; `span_mhz` is what each takes in now (`[lo, hi]` in MHz, where Hear it or a look has it for now included), `saved_span_mhz` what it takes in at its saved place (`center_mhz`), `gain_in_use_db` the gain it runs at now and `gain_capped` why it is lower than its own (through its upconverter, below 28.8 MHz, the band's measured gain, or a step down while it overloaded there; else null), `gain_lowered` true while it runs at a gain it stepped down to by itself, overloading through its upconverter with no gain given there (until it is tuned elsewhere, its settings change, nothing uses it any more, or Wavescribe starts again), `hf_gain_db` its gain through its upconverter, below 28.8 MHz, as you gave it there, `state` `set_aside` while it is set aside for another program (else null); a place is left out for a kind of radio the token may not be given ([below](#what-a-token-sees)); `scan=true` also lists the dongles plugged in, each with `shared` when another has its serial (Wavescribe can't tell those apart) |
| `GET /api/v1/receivers/{id}` | control | one receiver |
| `POST /api/v1/receivers` | control | add a receiver: `id`, `serial`, `center_mhz`, `gain_db`; an id already used is refused (code `exists`). While another dongle on USB has the same serial, the receiver is added and the answer says so: `warning`, the header's sentence (which of the two opens for it isn't certain, and may change when they are plugged in again; give each its own serial), and `guide`, where the hardware guide says how |
| `POST /api/v1/receivers/{id}` | control | change its `center_mhz`, `gain_db`, `sample_rate`, `ppm` or `antenna`; a retune that leaves stations out asks first (code `retune`); a centre its own tuner doesn't reach is refused (`not_reached`), as is one whose window would take in both sides of a V4's switch at 28.8 MHz (`path_switch`); the answer is the receiver as `GET /api/v1/receivers` gives it to that token |
| `DELETE /api/v1/receivers/{id}` | control | delete a receiver added on the page or here; refused while stations use it (code `in_use`, with their ids in `stations`), for one the stations file sets up (`in_file`), and for no such receiver (404, `not_found`, as every route that names a receiver) |
| `POST /api/v1/receivers/{id}/move`, `…/undo` | control | move it to `center_mhz` (`force` when stations pinned to it would stop, code `pinned`; `not_reached` and `path_switch` as for a change of its centre), and undo the last move: the answer says where it is (`receiver`), where Undo takes it (`undo`) and where another receiver could go instead (`instead`, on a `pinned` refusal too), each `center_mhz` left out for a kind of radio the token may not be given ([below](#what-a-token-sees)); with `look`, lend it there to be looked at instead, its saved centre untouched, by Hear it's rules (`take`, `stop_look`; codes `would_stop`, `looking`, `not_reached`, `held`): the answer is its `loan`, also in each receiver's row as `loan` (`was_mhz`, `center_mhz`, `paused`, `for`: `look` or `ear`), its places left out the same way |
| `DELETE /api/v1/receivers/{id}/loan`, `POST …/loan/keep` | control | send a lent receiver back (what it paused starts again; one lent to the ear stops it), or keep it where it went as a move (`moved`, `stopped`, `words`); `no_loan` when it isn't lent |
| `POST /api/v1/receivers/{id}/role` | control | what it is for, `role`: `look`, `stations`, `both`, or null for the default; a preference a look around and a plan follow, which stops and retunes nothing; receivers also list `role`, `role_default`, `role_when_default` (the role the default is, so a choice equal to it can be sent as null) and `colour_order` |
| `POST /api/v1/receivers/{id}/set-aside` | control | set it aside for another program (`on: true`): Wavescribe lets it go and opens it for nothing until it is taken back (`on: false`); what would open it meanwhile is refused with code `set_aside`. The answer is the receiver as `GET /api/v1/receivers/{id}` gives it to that token, and what it ended there (`stopped`) |
| `GET`, `POST`, `DELETE /api/v1/radio/receivers/{id}/check` | control | its last check of its setup and what a check would do now; check it (its stations stop for a few seconds); stop the check; no such receiver: 404, `not_found`, on all three |
| `POST /api/v1/receivers/{id}/monitor` | control | keep it running with no station, to watch its spectrum (`on`) |
| `GET /api/v1/receivers/{id}/spectrum` | control | what it takes in now: its spectrum line, where it is centred (`center_hz`) left out for a kind of radio the token may not be given, and each level (`db`) null where it has no value ([below](#what-a-token-sees)) |
| `GET /api/v1/receivers/{id}/waterfall` | control | its spectrum lines over time (`since`); a free receiver opens to be looked at; where they lie (`center_hz`, `lo_hz`, `hi_hz`) left out the same way as the spectrum's; each of `rows` is `[t, base64 bytes]`, a byte for each slot, lowest frequency first: level = `floor_db + byte × step_db`, and 255 is no value |
| `GET /api/v1/receivers/{id}/closeup` | control | a close look at part of a running receiver's window (`lo`, `hi` in MHz; `since`; `bins`, 64 to 1024): fine power bins, about 300 Hz each over 300 kHz, a line each half second, in the waterfall's rows; worked out from what the receiver takes in anyway, from the first ask until 3 s after the last, nothing tuned or started for it, two parts a receiver at once (a third takes the place of the one asked least recently). The part is cut to the window, clear of its edges, and at least 10 kHz wide (`lo_hz`, `hi_hz`, `bins`, `bin_hz` say what it gives). A receiver nothing runs on is refused (`closed`), as is a part outside its window (`outside_window`); one whose place the token may not be told is refused (`not_given`) before anything is worked out |
| `GET /api/v1/radio` | control | the Radio page's view: the region and its bands, the receivers, what was found, the scan, the spurs, what is kept of each kind; with `dongles=true`, and wherever no receiver is set up, also what is plugged in, as My setup shows it: the dongles no receiver uses (`dongles`, each with what else holds it), how many the system sees on USB (`usb_seen`), what holds those nothing here accounts for (`usb_held`) and why the listing failed, when it did (`listing`) |
| `GET /api/v1/radio/heard` | read | the frequencies the scans found (`band`), each with the note beside its Hear it (`hear_note`: a wide signal that isn't FM radio; null elsewhere) |
| `GET /api/v1/radio/events` | control | what happened on the radio, by band: found, caught, alerts, a receiver's trouble, overloads and each step down of a receiver's gain (`gain_lowered`, with `gain_db` the gain it went down to; not drawn on the Radio page's map yet); `hours` (at most 168) or `since` and `until` (at most a week apart) |
| `GET /api/v1/radio/catches` | read | what band watches caught, newest first: `hours`, `mhz`, `width_khz`, `stations`, `limit` |
| `GET /api/v1/radio/achievements` | read | the small firsts Wavescribe notes in finding stations, in their order, each with `title`, what it `takes` and when it was reached (`reached_at`, null: not yet) |
| `GET /api/v1/radio/spurs` | control | each dongle's own spurs, left out of what scans find |
| `GET`, `POST`, `DELETE /api/v1/radio/scan` | control | how the scan stands; sweep a band or range with one receiver (`device`, `band` or `start_mhz` and `stop_mhz`, `watch_minutes`, `rds`, `learn_spurs`, `pause` for a receiver that runs stations; a band or range its tuner doesn't reach at all is refused, `not_reached`; refused too while listening is paused, `paused`, for a receiver not known, `no_receiver`, one set aside, being checked, looking around or running stations without `pause`, `set_aside`, `checking`, `looking`, `busy`, while another scan runs, `scanning`, for `look_around` when the groups chosen aren't offered in the region, aren't known, or have no band the receiver tunes, `not_offered`, `unknown_group`, `out_of_band`, and for a band or range it can't read, `refused`); stop it. Phase `done` means the scan has let go of the receiver; stations it paused start again just after |
| `GET /api/v1/radio/scans?lo=…&hi=…` | control | a still picture of a stretch of the dial from the saved scans |
| `GET`, `POST`, `DELETE /api/v1/radio/look` | control | how the look around stands (with `failed`: each receiver that couldn't sweep, its `code` and the sentence that says what to do); look around with every free receiver (`groups`, `rds`), or only the `receivers` named, whatever their role (`chosen` in the answer; `bad_receiver` for one not known, `no_receiver` saying why when none of them is free); each stretch's picture is in `spectra` as soon as it is swept, final once its run is `done`; with `walk`, the quick pass is followed by a walk: the receivers' own sessions carried window by window over what was swept (status `walk`: `windows_done`, `windows_total`, `expected_s`, `left_s`, and `at`, one per walking receiver: `receiver`, `center_mhz`, `span_mhz`, `since`, `finds` each with `mhz`, `rung`, `waits`), phase `walking` meanwhile; with `places` (`mhz`, `width_khz` each), no sweep: a walk over the windows that hold them, each answered in `walk.places` (`mhz`, `seen` on this visit or not, `rung`, `waits`; `bad_places` when they aren't given right); refused too while listening is paused, `paused`, while a look runs, `looking`, for `groups` that aren't known or aren't offered in the region, `unknown_group`, `not_offered` (an empty `groups`, `receivers` or `places` is `bad_request`, 400), where no receiver tunes any of their bands, `out_of_band`, and when every free receiver is set aside, `set_aside`; stop it |
| `POST /api/v1/radio/look_around` | control | choose where to look around (`groups`, at least one, kept in the order given: a look sweeps them in that order where it costs no time); it asks nothing, whatever the groups hold; refused for groups that aren't known or aren't offered in the region, `unknown_group`, `not_offered` |
| `GET /api/v1/radio/confirmations` | control | what is confirmed for each kind of radio (`kinds`: `name`, `acts` with `at` and `by` or null, `says`) and what waits for a confirmation (`waiting`); every kind's one name (`kind_names`: `label`, `name`, `words`, `warning`); what may be done with each kind now (`kind_rules`, [below](#confirming-a-kind-of-radio)) |
| `POST`, `DELETE /api/v1/radio/confirmations/{kind}/{act}` | admin | confirm one sentence for a kind (`listen`, `keep_more`, `send_out`), or take it back; the answer says what that stopped or removes (`stopped`, `taking_back`, `count`) ([below](#confirming-a-kind-of-radio)) |
| `POST /api/v1/radio/tune` | control | make a station of a frequency: `device` (or `any`), `mhz`, `mode`, `language`, `translate_to`, `transcribe`, `translate`. A named receiver whose tuner doesn't go there is refused (`not_reached`), as is, on `any`, a frequency no receiver here is known to go to (one that hasn't said its tuner counts as an R820T); otherwise always saved: on `any`, one no receiver hears now waits (`waiting_why`); `receiver` is the receiver writing it (`id`, `center_mhz`, `moved`; `center_mhz` left out for a kind of radio the token may not be given, [below](#what-a-token-sees)), or null while it waits; a receiver lent elsewhere whose window hears it (the one named, or any) keeps the loan as its place, so it is written at once (`loan_kept`: `receiver`, `stopped`, `words`, and the move's answer with its undo) |
| `GET`, `POST`, `DELETE /api/v1/radio/ear` | control | what the ear plays (with `loan`: the receiver lent to it, `was_mhz`, `center_mhz`, `paused`); the closed squelch said (`squelch_words`) with the level that opens it (`squelch_lowest_db`); hear a frequency (`mhz`, `mode`, `receiver`, `squelch_db`: left out, the band's, open on medium wave, shortwave broadcasting, single-sideband and digital bands, else automatic; null, automatic; a number, that level in dBFS; one no receiver goes to is refused, `not_reached`) on a receiver that holds it, else on one borrowed for it, which goes back when the ear stops: one that would stop stations, a watch or their alerts only with `take` or the remembered choice "always" (else code `would_stop`, with `receiver`, `center_mhz`, `stations`, `watches`, `alerts`; carried as `would_stop` on an `acknowledge` refusal when both are due), one looking around or scanning only with `stop_look` (else `looking`, with `left_s`); any kind of radio, digital radio too (it sounds like noise: the `note` on its `hear` in `kind_rules` says so); stop it (a lent receiver goes back) |
| `POST /api/v1/radio/ear/keep` | control | keep the receiver lent to the ear where it went, as a move (`moved`, `stopped`, `words`); `no_loan` when none is lent |
| `GET`, `POST /api/v1/radio/ear/take` | read, admin | the remembered choice `take`: `ask` (the default) before a receiver is taken from what it runs, or `always`; setting it is an admin token's own call, named in the audit line as `act=ear_take` |
| `POST`, `DELETE /api/v1/radio/ear/scan`, `POST …/scan/lockout` | control | hear whoever talks on a list of channels (`freqs_mhz`, and `mode`: `nfm` by default), skipping channels of digital radio, which nothing decodes, and counting them (`skipped_digital`), and refusing a list of nothing else (code `fact`, with `kind`); end it; skip a channel |
| `GET /api/v1/radio/hand`, `GET`, `POST`, `DELETE /api/v1/radio/hand/{id}` | control | The hand tuner: each receiver as it has it; how one stands, with its spectrum (`lo`, `hi`) and its closed squelch said (`squelch_words`) with the level that opens it (`squelch_lowest_db`), as for the ear; tune one by hand (`mhz`, `mode`, `squelch_db` as for the ear: left out, the band's; null, automatic; a number, that level, `channel_khz`, `gain_db`, `pause`: a frequency outside what it hears moves it, stopping its stations; one its tuner doesn't go to is refused, `not_reached`); let it go. Asking keeps it tuned: nobody asking for about a minute, and nobody listening, lets it go |
| `POST`, `DELETE /api/v1/radio/hand/{id}/scan`, `POST …/lockout`, `POST …/station` | control | scan channels in what it hears (`freqs_mhz`, `mode`), stopping where someone talks; end the scan; skip a channel (`mhz`, `on`); add what it is tuned to as a station (`name`, `language`, `translate_to`, `does`, `retune`), which never confirms its kind of radio: the answer is the station as `POST /api/v1/radio/tune` gives it. The receiver takes a gain given to the hand tuner (`gain_db`; through its upconverter as its `hf_gain_db`), never a step down it took by itself, for every station it runs: while it runs others at another gain, that is asked first (code `retune`, with `gain_db` and `gain_stations`, which only this question has: it tells it from a move's), and a move's question says the gain too (`gain_db` and a sentence, no `gain_stations`); the answer says the gain taken (`receiver.gain_db`, `receiver.gain_words`) |
| `GET /api/v1/radio/found` | control | everything found and every place saved by hand, newest first (`band`, `limit`, `offset`): each with what was learnt about it (`words`) and its `state` |
| `POST /api/v1/radio/found` | control | save a place by hand to look at later (`mhz`, `name`, `note`); saved is not listened to |
| `DELETE /api/v1/radio/found/{id}` | control | forget a place of Found: its mark until it is on the air again, what the scans found there, and that it was saved |
| `POST /api/v1/radio/found/check` | control | look again at chosen places of Found only (`ids`, and `receivers`, at least one; left out or null: every free receiver): a look with no sweep over the windows that hold them, each place answered seen or not in its `walk.places`; `not_found` (404) for an id not in Found; refused as a look around is: while listening is paused, `paused`, for a receiver not known, `bad_receiver`, while a look runs, `looking`, when the groups chosen to look around in aren't known or aren't offered in the region, `unknown_group`, `not_offered`, where no receiver tunes any of their bands, `out_of_band`, when every free receiver is set aside, `set_aside`, and `no_receiver` saying why when none of the `receivers` named is free |
| `GET /api/v1/radio/marks` | control | what the receivers' detectors saw between `lo` and `hi` MHz (`receiver`), each with its `ladder`: how far it is identified, in words, and its `hear_note`: the sentence beside its Hear it where it is a wide signal that isn't FM radio, else null |
| `DELETE /api/v1/radio/marks/{id}` | control | forget a mark until it is on the air again |
| `POST /api/v1/radio/marks/{id}/ignore` | control | ignore a mark: it stays on the scale and is never called new |
| `DELETE /api/v1/radio/marks/{id}/ignore` | control | take back ignoring a mark |
| `POST`, `GET /api/v1/radio/moment` | control | listen to a signal for a moment and say what it is ([Listening for a moment](RADIO.md#listening-for-a-moment)): `POST` with `mhz` asks a receiver whose window takes it in, on already and free or writing stations, to listen at its next chance, with no retune; `GET ?mhz=` says how it goes (`state` `waiting`, `listening`, `heard`, `missed`, `taken_back` (listening to its kind was taken back before it was heard: said at once) or `none`, with `words`) and once heard `speech`, `music`, `sounds_like` (a guess, only where a speech model that tells languages apart is loaded already), `telling` (the language still being told) and `offer` (`language` and `words`: "Sounds like French. Add it as a station in French?", or with no guess "Speech heard. Which language is spoken?"). Nothing is added, and no words or sound are kept; what it heard is kept with the find, as a probe's is. Adding it is the station routes' own call. Refused (409) with its sentence and way out: `digital`, `ssb` (single sideband, which heard as AM would be noise taken for speech), `no_sound`, `cant_hear` (the music filter isn't here), `not_covered` (no receiver takes it in now; a look around doesn't go to shortwave yet), `busy` (with `receiver`), `paused` (listening is paused), and an unconfirmed kind's `acknowledge` with the call that confirms it (`kind`, `act`, `says`, `confirm`); first of all `terms`, until the terms of use as they are now are accepted. The kind is the find's own there, the one it is held and shown under, else the place's: a token not given it is refused `not_given` (403) by both, and told nothing |
| `GET /api/v1/radio/notes`, `POST /api/v1/radio/notes/{freq}` (in Hz) | control | the names, notes and tags given to frequencies; give one |
| `POST`, `DELETE /api/v1/radio/heard/{freq}` (in Hz), `DELETE /api/v1/radio/heard` | control | name a frequency the scans found; forget one, or all |
| `GET`, `POST /api/v1/radio/antennas`, `POST`, `DELETE /api/v1/radio/antennas/{id}` | control | the antennas and the kinds there are (`antenna_catalogue`: the catalogue's version), and per antenna and receiver how likely each band is on it (`reach`, `tuned_mhz`, `texts`); add one (`kind`, `name`, `size_cm`, `place`, `chargers_near`, `filtered`, `range_mhz`, `coated_glass`), change one, delete one (one from the stations file: 409, `from_file`); nothing is retuned |
| `GET /api/v1/radio/antenna_kinds` | read | the catalogue of antennas for the region in effect: every kind and group with how likely each band is with one, the length to set per band for a kind whose length is set (`set_cm`), and the lines said the same for every antenna; `version` changes only with what is in it ([RADIO.md](RADIO.md#tuners-and-antennas)) |
| `GET /api/v1/radio/antenna_reach` | read | how likely each band would be with an antenna not saved: `kind`, `size_cm`, `place`, `filtered`, `range_mhz` (`470-790`), `coated_glass`, `receiver` (its tuner) |
| `POST /api/v1/radio/policy/{cls}` | admin | what is kept of a kind of radio (`amateur`, `utility`, `private`, `digital`): `text_days` (a number of days more than 0, `"keep"`: as long as the general retention, or `"never"`: none kept, shown live only; `0` is refused, so that a number never means something else), `audio`, `export`; answers give `text_days` the same way; `text_days` longer than the default (but amateur radio's) or `audio` waits for its confirmation (`unconfirmed`); for digital radio, which gives no words, `text_days` is how long the frequency and time of each find are kept, and its sound is refused as that fact (`nothing_to_keep`) |
| `DELETE /api/v1/radio/policy` | admin | what is kept of each kind, back to the defaults |
| `POST /api/v1/radio/region` | admin | the region's band plan (`region`; `null`: from this Mac's locale); a station the new plan would put in a less strict kind keeps the one it has until that kind is confirmed; finds take the stricter kind the new plan gives their place at once ([RADIO.md](RADIO.md)); the answer says what that did: `finds_not_kept`, how many places found are now of a kind whose finds aren't kept (private radio's, by default), and `says`, a sentence ("2 finds now count as private radio; where they were heard is no longer kept."), null when none |

A band watch is a station: add it with `POST /api/v1/stations` and its `device` and `watch` (a
band's id, or `[lo_mhz, hi_mhz]`), start and stop it as any station. What it catches is at
`/radio/catches`. No route here plays sound: the ear's sound is the page's to play.

Stations you can add from here, after a look around ([RADIO.md](RADIO.md#stations-you-can-add-from-here)):

| Route | Scope | What it does |
|---|---|---|
| `GET /api/v1/radio/plan` | control | what was found and a plan for the receivers here: which receiver moves where to write what, what doesn't fit and why, what else the receivers and this Mac could carry, each part with `words`, and the receivers left free; `all`, `finds` (ids, or `none` for nothing chosen). `found.words` ends with what isn't listed: finds waiting for a confirmation (`asks_first`, with `after`) and digital signals, which nothing decodes (`seen_only`: `class`, `count`, `fact`) |
| `POST /api/v1/radio/plan` | control | add the finds chosen as stations (`finds`, `languages`, `plan`): their receivers move; a find of a kind not confirmed for listening is in `refused` (code `acknowledge`, with `says` and `confirm`), and a digital radio find, which nothing decodes, with code `fact`; the plan never lists or proposes digital finds |

A station added to a radio receiver that doesn't hear it where it is tuned is refused with code
`retune` until the same request comes with `retune: true`, as on the page.

Lines and alerts have the feed's shape ([FEED.md](FEED.md#event-format-version-1)). Every answer
that holds words heard on the air or written by a model carries `"untrusted": true`
([Security notes](#security-notes)). An answer to a question, and every summary, also says
whether an AI model wrote it: `ai_generated` (always true for an answer; for a summary, false
only when the model wasn't asked, as when nothing was said, and the words are Wavescribe's
own) and `model`, the id of the model that wrote it (null when none did). The MCP tools return
the same fields. Transcripts and translations don't carry them.

```sh
curl -s -H "Authorization: Bearer $TOKEN" "http://localhost:8765/api/v1/search?q=water"
curl -s -X POST -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \
     -d '{"question": "What was said about the roads this morning?"}' \
     http://localhost:8765/api/v1/ask
```

### Live events

`GET /api/v1/events` stays open and sends each event as it happens: `utterance` (a line, once
it is final, with the fields `/utterances` gives except where it was heard (`freq_hz`,
`label`, `band`, `channel`), `caught`, the rules it matched with their alerts (`hits`) and
whether its sound is kept (`audio`), which a later `/utterances` read gives), `alert`, and, when asked for, `status`
(every 10 s and at once when listening is paused or resumed, with each station and whether it
runs), `rds` (a change in a station's RDS, as `/rds/changes` gives it) and, with a control
token, `scan` (each time a scan or a look around moves on, with `scan` and `look` as
`/radio/scan` and `/radio/look` give them, a scan's spectrum left out).
`events=utterance,alert,status,rds,scan` chooses them (`utterance,alert` by default);
`stations` and `langs` narrow them. They come as Server-Sent Events, or as one line of JSON
each with `format=ndjson` or `Accept: application/x-ndjson`:

```sh
curl -sN -H "Authorization: Bearer $TOKEN" -H "Accept: application/x-ndjson" \
     "http://localhost:8765/api/v1/events?events=utterance,alert,status"
```

Each line and alert carries a cursor: the SSE `id` (an EventSource sends it back by itself when
it reconnects), or `cursor` in NDJSON. Reconnect with `since_id=<cursor>` and the lines missed
in between come first, each once. A quiet stream sends a comment (SSE) or an empty line
(NDJSON) every 15 s. Revoking the token ends its streams.

### Sound inputs

A station can hear one of this machine's sound inputs (`kind` `input`): a radio plugged in by
cable, or one held to the microphone. Its `input` names the input as `GET /api/v1/inputs` lists
it, by its name or as `{"device", "via", "key"}`; `via` left out is guessed, and when unsure
it is the microphone: only an input named Line In or Line Input (and not a microphone too) is
a cable without being said. Added that way, unsure, the answer's `guess` says so ("Taken as a
microphone, so what it hears stays on this Mac; if it's a cable from a radio, say so with
`stations via ID cable`", the command as typed in this install), null otherwise. A change of
the station's `input` corrects it, and may give `via` alone (`{"input": {"via": "cable"}}`):
the input stays the one it is, and anything else beside it is refused, `input_device` (a
station not on a sound input, `not_input`). A `key` given with an input is kept only where
`GET /api/v1/inputs` lists it with that name now, else dropped, and the input is found by its
name. Added with no `name`, it is called by what it
is (`Microphone`, `Microphone 2`, `Radio by cable`), never by its input's name, which stays on
this machine: only the page here and admin tokens used on this computer read `input.device`,
null to any other token (an admin token from another machine too), and the feed names the
station only. Its `privacy` is the kind of radio it hears,
broadcast unless given, and a change of it (`POST /api/v1/stations/{id}`) corrects it: what was
kept keeps the kind it was kept as, and what leaves goes by the stricter of that and the
station's now. A kind that asks a confirmation to listen to, as private radio does, is refused
with `acknowledge` until it is confirmed by its own call. Only a station on a sound input takes
a change of `privacy`.

Testing an input (`POST /api/v1/inputs/{id}/test`) also writes down what was said in the
seconds it listened to, by a speech model the stations use, through the worker that runs them
(never a second model beside one loaded for another language), in the `language` given or the
station's; a test that stopped waiting leaves no work behind for the model. Its `heard` says how that went: `state` is `words` (`words` holds them), `nothing`
(nothing understood), `no_model` (no speech model for that language is ready), `busy` (the
speech model was busy, with the stations or still loading) or `no_language` (none given, and no station hears
it); `language` is the one it was written down in, and `says`, for every state but `words`,
why there are none and what to do. Nothing of it is kept: the sound stays in memory for the
call, and the words go to this caller alone, never to the store, the feed, an output, an alert
or a log line, a microphone's included.

A station on an input is listed with `input`: `device`, `via`, `level` and `level_db` (how loud
what comes in is while it runs, else null), `keeps_sound` (never for a microphone: its sound is
neither kept nor played, `/audio/{id}.pcm` refuses it, and only its words go by its kind of
radio) and `state`: null while it hears, else why not, with the sentence in `reason`, which
names the input by what it is (the microphone, the sound input), never by its name:
`unplugged` (it looks again every few seconds, and starts again by itself once the input is
back, found by its name when its key changed), `microphone_ask` (the system asks the person
whether this may record), `microphone_unanswered` (the question can't be shown where this
runs: at once as the background service, which records nothing until it is answered; outside
the Mac app, after half a minute with no answer) or `microphone_refused`. The page's status and live
events carry `microphone_on` while a station on a microphone runs (to another machine, only one
let out).

A microphone hears the room too, so what a station on one writes down stays on this machine
until the person lets it out (`POST /api/v1/stations/{id}/microphone`; its `input.leaves`
says which, null for a cable). Until then nothing of it leaves, whatever its kind of radio,
and nothing below an admin on this machine is told of it: other machines, the feed, live
events, webhooks, pushes, followers, a model that runs elsewhere, `/metrics` (whose totals
still count its work) and every token but an admin token used on this machine get none of its
lines or alerts, its level, whether it runs or its row, and an alert heard on it and on
another station too leaves without its words and without naming it. Only the page here and an
admin token used on this machine read it as the page does, and start, stop or change it: to
anything else each of its routes answers exactly as for an id no station has (`not_found`),
and a resume from another machine leaves it stopped. What is done on this machine only
(letting a microphone out or counting it as a cable, the inputs and their test, giving a
station an input) is refused from elsewhere, `inputs_here_only`, whatever the station.
Given another input, it stays here again until let out.
An input whose `via` is left out takes the whole guess: by its name, and as a line input
where it is listed (asked as the stations load, and as one is added); unsure, it is the
microphone. One that sounds like a microphone (the machine's own input but its Line In, a
Bluetooth one, or one named a microphone) counts as one whatever a change through the API
says: a change or a new station saying `cable` for it is refused, `microphone_guessed`, and
only the call above with `cable` counts it as a cable (its `input.via` then says `cable`).
A change that says its input is a microphone undoes that call, the stricter way: counted as a
cable or let out, it is a microphone kept here again. Said in the stations file, by the
person's own hand, `via` is taken as it is: `microphone` there wins over an admin's cable each
time the file is read, and the call above refuses `cable` for it, `file_says_microphone`. An
alert left waiting for a webhook when the app stopped is judged again as it starts, by the
same rule.

## Refusals

A refusal is JSON, `{"error": "…", "code": "…"}`, sometimes with more fields. `error` is a
sentence for a person; `code` is for the program.

| Status | `code` | Why |
|---|---|---|
| 400 | `bad_request` | a parameter or a body field the route declares doesn't fit it (missing where it is required, of a wrong type, out of its bounds; a frequency of a wrong type is told the shape it takes, with an example: `body.mhz must be array, e.g. [145.5]`), a number in a query that is `nan` or `inf`, a parameter it doesn't take, or a body field it doesn't take where it lists all it takes (such as `POST /api/v1/terms/accept`); `fields` lists each; or something Wavescribe turns down, said as the page says it (the model hub out of reach, say) |
| 400 | `bad_json` | the body isn't JSON |
| 400 | `bad_station`, `bad_tz` | a window of lines or the days asked of no one station, or of Caught on the air with other stations; a time zone this machine doesn't know |
| 401 | `token_required`, `bad_token` | no token, or one that doesn't exist (revoked, or not whole); an Authorization header that holds no `Bearer <token>` is a bad token, never a request without one |
| 403 | `remote_off` | a `control` or `admin` token made for the Wavescribe machine, used from elsewhere |
| 403 | `scope` | the token's scopes don't include `needs` |
| 403 | `remote_ask_off`, `here_only` | a question or a digest from another machine without `serve --allow-remote-ask`; reading a digest aloud, or stopping it, from another machine |
| 403 | `not_given` | the request aims at a frequency of a kind of radio the token isn't given, named in `kind`; nothing is done ([What a token sees](#what-a-token-sees)) |
| 404 | `no_route`, `not_found` | no such route; nothing by that id (a station, a receiver, a token, a model…), or a path part that can't be one (`fields` says which). A digest's `not_found` says which in `missing`: `summary` (none kept with that number), `kept` (a digest just made is no longer kept to be read aloud), `making` (none being made with that id: finished already, or the id is mistyped) |
| 405 | `method_not_allowed` | the route takes other methods (`Allow` lists them) |
| 409 | `terms` | the terms of use aren't accepted yet: what would receive, download, process or send waits for them; `read` and `accept` name the routes ([The terms of use](#the-terms-of-use)) |
| 409 | Wavescribe's own | the request is understood, and Wavescribe refuses it as things stand: `unconfirmed`, `acknowledge`, `retune`, `switched_off`, `closed` (nothing runs where it is aimed), `outside_window` (a part a receiver's window doesn't take in) and others, with the page's own sentence |
| 409 | `stopping` | a station this start or change starts again still lets go of its old source (stopped a moment ago, or moved to a new address or receiver): it starts by itself once that source has ended, and what was asked stays done. The routes that list it in `x-refusals` can answer it, for their own change or for one made elsewhere a moment before |
| 409 | `no_llm`, `no_model` | a question or a digest with no model that writes in this run; or with one that couldn't be loaded (not enough free memory, its files damaged or gone), or where the assistant runs gave no answer and nothing answered for it, said in plain words with what to do, at once |
| 413 | `too_large` | a body larger than the limit |
| 429 | `slow_down`, `busy` | too many requests with this token, or a question refused for now, with the limit it met in `limit`: `questions` (several already wait for the model) or `model` (the model has too much other work waiting); `Retry-After` says when to try again |
| 500 | `internal` | something went wrong in Wavescribe itself while answering: not the request's fault, and never a refusal. The cause is in Wavescribe's log; try again |
| 503 | `busy` | a digest not made in time, or the line of digests full; `retry_after_s` and `Retry-After` say when to try again. Other machines are also answered 503 in plain text, not JSON, with `Retry-After`, while they hold too many connections or too many follow live events (`/events`) |
| 504 | `timeout` | no answer to a question in time |

`not_reached` is the one code for a frequency or a centre a receiver's tuner doesn't go to: a
tune, a station made on a receiver, the hand tuner, Hear it, a move or a change of centre, a
loan to look at it, and a scan. Earlier versions answered most of these with `out_of_band` (a
loan with `out_of_reach`). `out_of_band` now says only that no receiver here can be placed to
hear a new station, or that none tunes any band a look around was asked for.

## Limits

- A request body may have at most 16,384 bytes. A scan's (`POST /api/v1/radio/ear/scan`,
  `POST /api/v1/radio/hand/{id}/scan`) may list every channel of the widest band heard by ear:
  2,401 channels, in a body of up to 54,800 bytes.
- Each token may make 5 requests a second on average, and 30 at once after a quiet spell.
  Another token has its own allowance. The page's own requests, with no token, aren't counted,
  its questions and digests neither. All that read along with no token, from wherever they come,
  share one allowance, as one token's.
- Questions (`/ask`) are slow and use the model: a token may ask 3 a minute, questions and
  digests together; the page on this machine asks as often as it likes. A few questions are
  answered at once in all, the page's too; past that the answer is 429 `busy` (`limit`). An answer waits at
  most 180 s (504 `timeout`, saying whether the answer was stopped there or never began because
  the model was busy); the model stops at its next word and goes back to its other work. While the
  built-in language model is stuck (no word for 5 minutes), questions are refused at once with
  409 `no_model` and the sentence. From another machine, questions need
  `serve --allow-remote-ask` (403 `remote_ask_off`).
- A digest spends the model as a question does: it passes the same gate, and shares the
  token's 3 a minute. One not made in time, or finding the line full, is 503 `busy` with
  `retry_after_s` and `Retry-After`.
- A token may hold 4 event streams open at once.

## What a token sees

A token limits what a program does through `/api/v1` and `/feed/v1`. The page needs no token: a
program on this machine, not through a proxy, that sends the page's `X-Wavescribe` header is
answered by `/api/v1` with no token as an `admin` token made with `--all-kept` is, which, without this machine's control key, makes no
`admin` token, nor a token for other machines (`remote`); with the key it is the person there
([Tokens that make tokens](#tokens-that-make-tokens)). So a token limits a program on another machine, or one on this machine
that sends a token to `/api/v1`. Where the page's reads need no token, a request to `/api/v1` with
none reads along, from this machine without that header, and from another machine with it or
without: what was said, as a `read` token used from another machine reads it, and a question or a
digest where [Tokens](#tokens) says, on the routes it lists and no other.

A token is given some kinds of radio, whatever its scope. One made with `--all-kept` and used on
this machine is given every kind and reads everything kept, as the page does. Any other token,
an `admin` one included, is given the kinds that may leave this machine (*What's kept of each
kind of radio*, on the Radio tab). Spectrum no band plan lists counts as private radio, and so
does a kind this version doesn't know. What a token isn't given is kept from it in three ways,
the first the strongest:

1. **What was said** on radio of a kind it isn't given is left out.
2. **Stations** of such a kind are left out, and what it aims at such a frequency is refused.
3. **The radio's instruments** leave the frequencies, places and levels of such kinds out of their
   answers, as listed below; what remains can still tell roughly where such radio is.

### What was said

What was said on a station of a kind of radio that may not leave this machine (its lines, their
translations, and every summary, answer and alert that quotes them) is left out for every token
but one made with `--all-kept` and used on this machine, wherever it would be quoted: the feed,
the lines and search here, Ask's answers, digests, alerts, live events and the agent tools. The
same goes for what a station no longer configured left behind. An alert heard on such a station
comes without its words; one heard only on kinds whose alerts stay on this machine until the
person confirms they may be sent out doesn't come at all.

Alerts come the same way from `GET /api/v1/alerts`, `GET /api/v1/alerts/{id}`, `GET /api/v1/events`
and the agent tools' `wait_for_events`: as `/feed/v1` gives them, and then an alert first heard on
a station of a kind the token isn't given is left out whole, and such stations are left out of any
other alert's list of stations. `/feed/v1`'s own alerts follow only the feed's rules.

### Stations

A token sees and runs only the stations of the kinds of radio it is given, whatever its scope.
Any other station is none to it. It is left out of every list of stations (such as each
receiver's, setup's, an alert's, what a loan or a check paused, what a move or a keep stopped,
the stations the home language follows, those a model is used by) and of the count
`GET /api/v1/status` gives; an alert first heard on it is left out whole; a sentence that would
name it says "a station" instead, once however many there are; and its routes
(`/api/v1/stations/{id}` and those under it) answer 404 `not_found`, as for a station that
doesn't exist. Its id or name can still show in these places:

- The words of a refused change (adding or renaming a station, and the like), and the id a change
  makes. Names and ids are shared by every station: adding or renaming a station, or making one
  of a frequency, is refused when its name or id is one such a station already holds, and an id
  made from a name steps past one already held (`-2`); either tells the token that such a station
  exists.
- `/feed/v1`'s alerts (each alert's `station` and `stations`).
- An alert rule's stations (`GET /rules`, with a `read` token).
- The digest schedule's stations (`GET /digest/schedule`, with a `read` token).
- An output's stations (`GET /outputs`, and the output `POST /outputs` answers with,
  with an `admin` token).

The last three are settings, given as they are kept, so that sending one back as it was read
changes nothing; what the rules' answer works out beside them (`uncovered`, the languages no rule
covers, by station) still leaves such stations out. A station made of a frequency and given no name
is named after its frequency or its band's channel, so its id tells that frequency wherever the id
shows.

A `read` token sees its stations without the address their audio comes from, except one made
with `--all-kept` and used on this machine, which sees them whole. A `control` or `admin` token
sees them whole, as the page does, to run them: each one's id and name, its frequencies (`mhz`,
`fm_mhz`), where a receiver must sit to hear it (`reach_center_mhz`) and the sentences that say why
it waits or can't run (`reason`, `waiting_why`, `out_of_reach`); and in each receiver's list of
stations, those it writes (`id`, `name`, `mhz`), which tell roughly where that receiver sits. The
sentence that says a station's receiver doesn't hear it (`out_of_reach`, and every answer that holds
it) says what the receiver hears where it is tuned only where the kind of radio at that receiver's
centre may be given. Wherever an answer names a station, it names it by its id and name, which for a
station made of a frequency say that frequency.

What a token aims at a kind of radio it isn't given is refused, 403 `not_given` with that
`kind`, and the request is not carried out. A frequency goes by the band plan's kind there, and
the refusal names the frequency the request gave. A station goes by the kind it would be made in
(the band plan's kind at each of its frequencies, its channel as wide as it is made, each kind a
watch covers, its `privacy_floor`, a remote station's stated `privacy`), and the refusal
names that kind and no frequency: "It is for <kind>, and this token isn't given that kind of
radio." So it is with:

- making a station of such a frequency, or giving one such a frequency, settings that make the
  station such a kind (a floor, a channel wider than its band's, as wide as broadcast FM, a remote
  station said to be of it) or a watch over a band or range of such a kind (`POST /radio/tune`,
  `POST /stations`, `POST /stations/{id}`);
- hearing it (`POST /radio/ear`), or tuning the hand tuner there (`POST /radio/hand/{id}`);
- a list of channels holding one (Hear whoever talks, a hand tuner's scan), and skipping one
  (`…/lockout`);
- making a station of what the hand tuner is tuned to, when it is tuned to such a kind or when
  the station as it would be made (as wide as it is made) is of such a kind;
- a place a look checks again (`places`);
- saving, naming, noting or forgetting such a frequency (`POST /radio/found`,
  `POST /radio/heard/{freq}`, `POST /radio/notes/{freq}`, `DELETE /radio/heard/{freq}`), the
  same whether or not a signal is there.

Where a fact rules an act out for every token (Hear it never plays digital radio), that act's own
refusal (`fact`) answers instead.

### The radio's instruments

The receivers (their places, spectrum and waterfall), scans, looks around and their walks, the
detectors' marks, Found and the plan, the names and notes given to frequencies, the hand tuner
and the ear are the radio's instruments. Their routes need a `control` token, except the
frequencies the scans found, what band watches caught and the ear's choice to borrow a receiver
(`GET /radio/heard`, `GET /radio/catches`, `GET /radio/ear/take`), which a `read` token reads.
Their answers leave out the frequencies, places and levels of kinds of radio the token isn't
given, as follows.

What was found on the radio is given only of the kinds of radio the token is given: the
frequencies the scans found, the places in Found and the plan's finds, a scan's, a still's and a
look's finds (and a look's count of finds for a group where one is left out, as null), the
detectors' marks, the events in what happened on the radio (each by its own kind, an overload by
the kind at its receiver's centre; a receiver's trouble has no frequency and is always told), the
names and notes given to frequencies (a note at a find by the find's own kind, which a find
wider than its band can make stricter), and the channel someone talks on in Hear whoever talks. A
range swept is told only where every kind of radio over it is given, as far as a signal inside
it reaches past its edges: a scan's range and what says it (`start_mhz`, `stop_mhz`, `what`,
`band`, `note`, `error`), each run of a look and each receiver sweeping in it (`lo_mhz`,
`hi_mhz`, `bands`), and where a sweep's picture reaches (`start_mhz`, `stop_mhz`, `warnings`). Of
a look's walk, where each walking receiver is, what it finds and each place checked again are
given where their kind is. Where a line was heard (`freq_hz`, `label`, `band` and `channel` of
`GET /utterances`' and `GET /search`'s lines) is given where its kind is, and otherwise null, as
for a stream, which has none. To every token but one that reads everything kept on this machine, a
still of the dial (`GET /radio/scans`) spans the stretch asked for, leaves out what its scan swept
(`what`), has no value in the slots its scan didn't reach, and is null when no find or level of it
is left. A stretch needing more slots than its scan keeps comes in at most 2,000 equal slots, each
the strongest level inside it, or null.

What a receiver takes in (its spectrum, waterfall and close-up, the hand tuner's spectrum) and a sweep's
picture are power, not anything heard: a level for each equal slot of a stretch. A slot within
15 kHz of a kind of radio the token may not be given (as far as a signal inside it reaches past
its edges) has no value, and a picture whose place is
left out (by the rule below, or as a range swept is) has no value anywhere: beside slots with no
value, its levels would say where the kinds' edges fall in it, and so where it is. In a list of
levels (`db`), null is no value: no reading there, or a kind of radio this token may not be
given. In a waterfall row's bytes, no value is 255; real levels top out at 254. What is said of
all of a picture's power (`clipped`, `noise_db`) is left out when any slot has no value.

A withheld field is left out of the answer, except where null already means none, which a
withheld value then reads as. Such are a level (an element of a list, not a key), a look's count
of finds for a group, the ear's nearest mark (`nearest_mark`, null whenever no mark is near), the
channel a scan holds (`holding_mhz`, null while it holds none) and a still of the dial with no
find or level left.

Beside the stations it sees and the ids and names listed under Stations, a field that would give
a token a frequency of a kind of radio it may not be given is left out of the answer, or reads as
null as above. The centre of a receiver Hear it or the hand tuner plays on sits a fixed offset from
what it plays, so a token given that frequency can work the centre out, though the centre itself is
left out when its kind isn't one the token is given. The other way holds too: the place of a
receiver the hand tuner plays on is told by the kind at its centre, so from the same offset it
tells a token what the hand tuner is tuned to, even a frequency of a kind the token isn't given.
What is left out:

- While Hear it plays such a kind, the ear says its mode, band and kind, not its frequency, its
  signal or who talks in its scan.
- Where a receiver sits is told only when the kind at its centre may be given and, while Hear it
  plays on it (lent to it or not), the kind Hear it plays as well, since its window holds that
  frequency. In every view of the receivers (their list, the radio view, setting one aside), a
  receiver's centre and saved span go by the kind at that centre, where a cover sends it back by
  the kind there, and what it takes in now by the kind at its middle.
- Changing a receiver answers with it as the receivers' list gives it. Moving one and undoing a
  move say where it is, where it was (`undo`) and where another receiver could go instead
  (`instead`, on a `pinned` refusal too), each by the kind at that centre, as the list judges a
  centre. Where it is goes also by the kind Hear it plays while it plays on that receiver, lent
  to it or not; `undo` does only while Hear it plays on it unlent, since its saved place is then
  where Hear it plays. The move that keeping a loan makes says where another could go instead
  the same way.
- What places a receiver's spectrum and waterfall (`center_hz`, `lo_hz`, `hi_hz`) is left out by
  the same rule as where the receiver sits, and then none of their levels has a value. Its
  close-up isn't given at all then (`not_given`).
- Of a receiver lent to Hear it or to a look, where the loan has it now goes by that rule, and
  where it was saved by the kind there.
- Of the receiver Hear it plays on, what it takes in now is told only when where it sits may be
  told: for one lent to Hear it, where the loan has it; for one it isn't lent to (kept where a
  loan took it, or heard where it sat), its own place, so its centre and saved span are left out
  too while Hear it plays there a kind the token may not be given.
- Keeping the receiver lent to Hear it where it went says where it stays only when the kind at
  its centre and the kind Hear it played there may both be given, in the answer and in its
  sentence; where it was goes by the kind there.
- A station's answer (making one of a frequency or of what the hand tuner is tuned to, adding
  one, starting one) says where the receiver writing it is (`receiver.center_mhz`) by the same
  rule, also by the kind Hear it plays while it plays on that receiver, lent to it or not; a loan
  the station keeps as its place (`loan_kept`) is told as keeping one is.
- A scan's channels of such a kind (Hear whoever talks, a hand tuner's) are left out of its
  lists, with who talks on them.
- A hand tuner on such a kind leaves out what is on the air there, who talks and where it is. On
  any kind, its centre and what it takes in go by the kind at its centre and, while Hear it plays
  on that receiver, as the receivers' list gives them; where they are left out, so is where its
  spectrum reaches (`start_hz`, `stop_hz`).

What is addressed by id answers as for an id no such thing has: a mark (404 `not_found`), a place
of Found (404 `not_found`, in `POST /radio/found/check` too) and a find chosen in the plan
(`unknown_find`). Forgetting every frequency the scans found (`DELETE /radio/heard`) forgets only
those of the token's kinds. A sweep runs over any range (a scan, a look around): what it finds and
where it reaches are given as above, so one over a range wholly of kinds not given runs and comes
back with no finds and no levels. Moving a receiver or changing its centre is allowed whatever the
kind there, and the answer says where it is as above.

The instruments show the air, so what an answer keeps (its length, which rows are there, where a
receiver could go) can still tell roughly where radio of a kind the token isn't given is. This is
a filter on answers, not a way to hide that a kind of radio is in use or where.

## Confirming a kind of radio

Wavescribe asks three things once for each kind of radio, never per station or per call, each
in one sentence that is the person's to answer for ([RADIO.md](RADIO.md#what-wavescribe-asks-you-once-per-kind)):

- `listen`: listening to aircraft and ship radio (`utility`) or to walkie-talkies, business
  radio and unlisted frequencies (`private`). "Some countries restrict this, so Wavescribe asks:
  I confirm I may listen to {kind} where I am and keep its transcript on this Mac for {its
  default days}, and I take responsibility for it." (`private`, which keeps nothing by default,
  has no part about its transcript.) Each sentence opens with why Wavescribe asks: it is the
  app's safeguard, and the person confirms they may do it where they are.
- `keep_more`: keeping a kind's words longer than its default (3 days for `utility`; any days for
  `private`, which keeps nothing by default) or its sound (`amateur` too, whose words never ask).
- `send_out`: letting a kind other than broadcast leave this Mac (the feed, webhooks, alerts,
  followers). Alerts heard only on radio that may not leave stay on this Mac until then.

Looking around, sweeping a band and tuning a digital frequency ask nothing: a sweep finds where
signals are, never what they carry, and digital radio is never decoded.

`GET /api/v1/radio/confirmations` says what is confirmed, by whom and when (`by`: `page`, `cli`
for a command on this machine that sends its control key, `token <id>`, `stations file`,
`earlier version`), each sentence (`says`), what taking each
given one back would do now (`taking_back`: a sentence with counts, the one the page shows
beside it) and the number that take-back would answer as `count` (`taking_back_count`, counted
the same way; each null where it isn't given), and what the person chose that waits for one
(`waiting`, one line each). `POST
/api/v1/radio/confirmations/{kind}/{act}` confirms one, with an admin token, as its own call:
nothing else confirms as a side effect, not even an admin token's other calls, and `acknowledge`
is no field of any route here. `DELETE` takes one back, as easily, with no second step, and
says what it did: `taking_back`, the sentence the confirmations gave just before, and `count`
(the stations and watches switched off for `listen`, all it removes for `keep_more`, so 0
exactly when it removes nothing, 0 for `send_out`); and `stopped`: for `listen` the stations of that kind, now off
until confirmed again and still listed, the ear or a hand-tuned receiver on it (`ear`,
`tuned`), and the scans that left its channels out (`scans`: the receivers whose scans go on
with their others; `scans_stopped`: those with none left, which stopped where they are); for
`keep_more` its sound, how long its text is kept now, and what it removes (`removes`: `lines`,
`sound`, `catches`, `finds`, `alerts`); for `send_out` that it no longer leaves. Taking back
`keep_more` undoes what it gave within a minute: the kind's words older than its default days
(all of private radio's; none of amateur radio's, whose `keep_more` is its sound alone), with
their translations, catches, finds and alerts' words, and all its kept sound. Turning the days
or the sound down instead (`POST /api/v1/radio/policy/{cls}`) keeps what is already there until
its time: a shorter time removes only what is older than it. Taking back `listen` or `send_out`
removes nothing, and what has already left can't be called back. One the stations file gives is
refused there (code `in_file`, 409, and its `taking_back` says so): only the file takes it
back. A kind that asks nothing is 404, an act a kind
doesn't ask 400; keeping more of digital radio, only noise as nothing decodes it, is refused as that
fact (`nothing_to_keep`, 409). `POST /api/v1/stations/{id}/confirm` confirms listening for the
station's kind; a station a change of region kept as the stricter kind it had (its
`privacy_region` names the kind this region counts it as) follows the region with
`follow_region` naming that kind, as the person was shown it: that kind is confirmed and the
stricter one dropped, as the page's note on the station does. Where the station no longer has
that kind to follow (the region changed again meanwhile), it is refused (`region_changed`, 409,
with its `privacy` and `privacy_region` now) and nothing is confirmed, no other kind in its
place. Laws on radio that isn't broadcast differ by country ([RADIO.md](RADIO.md)):
each kind's `warning` (in `kind_names`) says what to check, and goes beside its confirmation.

Nothing a confirmation can give is refused otherwise: every kind has a cautious default and the
person's own choice. `kind_rules` (in the confirmations, and in the page's `/api/state`) says,
for each kind, what may be done with it now, so a program offers what the page offers:
`offers` holds `add` (add a frequency as a station), `hear`, `scan`, `watch`, `ear` (offered as
the nearest station, and listened to for a moment) and `caught` (Read's Caught on the air), each
`{now, after, fact, setting, note}`: whether it may be done now, the confirmation that gives it
(`listen`, `keep_more`; null: open to everyone, or confirmed already), the fact that rules it out
whatever is confirmed (only digital radio's: nothing decodes it), or null, `setting`, the
sentence when one of the person's settings closes it now, or null (private radio's `caught` once
keeping more is confirmed but its words are kept no days: "Its words aren't kept now: set how
long under What's kept."), and `note`, the sentence that goes beside it where it is offered, or
null (digital radio's `hear`, open to everyone: "Digital radio: it will sound like noise;
Wavescribe has no decoder for it."). `marks_quiet` says whether its marks show only as seen on the dial
now, until listening to it is confirmed (private radio's, by default). `kept` holds `line` (what is kept, in a few
words), `found_line` (how long the frequency and time of its finds are kept, as a sentence;
null for digital radio, whose `line` says it), `days` (how long its words are kept; 0: not at all; null: as long as the store keeps
text; for digital radio, the frequency and time of each find), `sound` and `leaves` (whether it
may leave this Mac now). From a terminal, `wavescribe radio kept` says the same and changes it.

A call that needs a confirmation not given is refused with 409 and what to do: tuning, hearing
or a station of a kind not confirmed for listening with code `acknowledge`, and starting a
station with code `unconfirmed`; keeping more or letting a kind leave (`/radio/policy/{cls}`)
with code `unconfirmed`. Each answer names the kind (`kind`), the act (`act`), the sentence
(`says`) and the call that confirms it (`confirm`); the words of an `acknowledge` refusal
(`error`) end with that call too ("a program confirms it with POST
/api/v1/radio/confirmations/private/listen"). Each confirmation is named in the audit
line (`act=confirm`, and `act=withdraw` for one taken back) and logged with its kind, act and
token. The built-in assistant never confirms for the person: it asks them. Digital radio is never
decoded, confirmed or not.

Changing what is kept of a kind of radio, or the region, is a setting: an admin token's own call,
never part of another, named in the audit line as `act=retention` or `act=region`.

## The first run

A program or an agent can walk the first run with no screen, as the page and `wavescribe setup`
do: what it shows with a read token, the choices with a control token. Nothing here accepts the
terms of use or confirms a kind of radio; those are their own calls
([below](#the-terms-of-use), [Confirming a kind of radio](#confirming-a-kind-of-radio)). The
answers have the page's own fields, which can change with the page.

| Route | Scope | What it does |
|---|---|---|
| `GET /api/v1/setup` | read | the steps and how each stands, the next one, the goals chosen |
| `POST /api/v1/setup/steps/{id}` | control | a step `done`, `skipped` or `null` (to do); an id that names no step: 404, `not_found` |
| `POST /api/v1/setup/skip`, `POST /api/v1/setup/restart` | control | skip every step not done (nothing else changes, nothing is accepted); every step to do again, the choices kept |
| `POST /api/v1/setup/goals` | control | what Wavescribe is for here: `goals`, such as `fm_radio` or `translate`; a goal there is none of: 400, `unknown_goal` |
| `GET`, `POST /api/v1/setup/where` | read, admin | the country chosen and the countries (`lang`); with none chosen, `suggestions` (`{country, name, from}`): this Mac's time zone's country first, then its region setting's, one when they agree, never applied (`suggestion` is the first of them); choose it (`country`, two letters; `null` clears it), which also chooses the band plan's region, named in the audit line as `act=region`, and answers `finds_not_kept` and `says` as `POST /api/v1/radio/region` does; two letters that name no country: 400, `bad_country` |
| `GET`, `POST /api/v1/setup/languages` | read, control | the languages on the air (`on_air`: BCP-47 tags, `"detect"` when not known yet, or `null`); a language that isn't a BCP-47 tag: 400, `bad_language` |
| `POST /api/v1/setup/jobs/{job}` | control | decline a job knowingly (`translation`, `rules_in_words`, `summaries`): `declined`; `false` wants it again, and so do choosing where the assistant runs (`POST /api/v1/jobs/assistant`: `rules_in_words` and `summaries`) and downloading a model (the jobs that model does): by `models fetch` naming it on the command line, once it is downloaded; on the page or by `POST /api/v1/models/{id}/fetch`, once its download is under way; a job that can't be declined: 404, `not_found` |
| `GET /api/v1/setup/kinds` | read | each kind of radio, its bands here, its rule and whether it is confirmed |
| `GET /api/v1/setup/receivers` | control | each receiver, plugged in or free, its antenna, what it is for (`role`, `role_default`, `role_when_default`) and stations, and the dongles found that no receiver uses |
| `GET /api/v1/setup/ready` | read | per goal chosen, whether it is ready with no internet, and the downloads in order; with no goal chosen, no goal, job or download |
| `GET`, `POST`, `DELETE /api/v1/setup/downloads` | read, admin, admin | how the downloads stand; download the missing models one batch after another (or `ids`), each licence checked and none accepted; stop |
| `GET /api/v1/guides/videos` | read | the short videos for each screen this version lists, which are on this Mac and their download (the fields of `wavescribe guides videos --json`, [AGENT_TOOLS.md](AGENT_TOOLS.md)); read from this Mac's files, before the terms of use too |
| `POST /api/v1/guides/videos/download`, `POST …/stop`, `DELETE /api/v1/guides/videos` | admin | download the videos not on this Mac as one download, over https only (`not_listed`, `no_room`, `terms`); stop it (`not_downloading`); remove the downloaded copy, never those that come with Wavescribe (`downloading`), with `freed_mb` |

## A first run with no screen

From a fresh home to stations being written, with only the command line, or only an agent's tool
calls (`wavescribe mcp`, [AGENT_TOOLS.md](AGENT_TOOLS.md)): the operations are the same, with
`_` for `-` in their names. The person makes the tokens on the Wavescribe machine and gives
each step the one it needs.

1. Start Wavescribe and make the tokens, on the Wavescribe machine:

   ```sh
   wavescribe serve &
   wavescribe token make --scope read --out read.token
   wavescribe token make --scope control --out control.token
   wavescribe token make --scope admin --out admin.token
   ```

2. Read the terms of use, then accept them, on the Wavescribe machine:

   ```sh
   wavescribe api get-terms --token-file read.token    # the text, version and sha256
   wavescribe terms accept --version 2
   ```

   An agent calls `get_terms`, shows the person the text, and only on their word calls
   `accept_terms` with an admin token, with the `version` and `sha256` it was shown
   ([The terms of use](#the-terms-of-use)). Until then, what would receive or send answers 409
   `terms`; with a read token, `accept_terms` answers 403 `scope` with `needs: "admin"`.

3. The first run's choices:

   ```sh
   wavescribe api set-setup-where --country IE --token-file admin.token   # also the region
   wavescribe api set-setup-goals --goals internet_stations fm_radio --token-file control.token
   wavescribe api set-setup-languages --on-air detect --token-file control.token   # not known yet
   wavescribe api set-setup-languages --on-air fr-CA --token-file control.token
   wavescribe api set-setup-job translation --declined --token-file control.token
   wavescribe api get-setup-receivers --token-file control.token   # "found": dongles plugged in
   wavescribe api add-receiver --id a --serial <serial> --center-mhz 98.6 --gain-db 30 \
       --token-file control.token
   wavescribe api set-receiver-role a --role both --token-file control.token
   wavescribe api get-setup-ready --token-file read.token   # what each goal chosen needs, in order
   ```

   The models a goal needs come with `start-setup-downloads` (admin): each licence is checked,
   none is accepted, and a model whose licence asks first waits for `accept-model-licence`
   (admin, [Accepting a licence](#accepting-a-licence)).

4. An internet station, by its address, or one found with `search-station-catalog` (the
   catalogue is empty until `refresh-station-catalog` fetches it, which needs the internet);
   then what it said:

   ```sh
   wavescribe api add-station --name "Evening news" --stream <address> --language fr-CA \
       --token-file control.token
   wavescribe api start-station <id> --token-file control.token
   wavescribe api list-utterances --token-file read.token
   ```

5. Finish the first run: `set-setup-step <step> --state done` for each step done, then
   `skip-setup` skips the steps left (nothing else changes, nothing is accepted). `get-setup`
   then has `finished`.

6. Look around with the receivers and add what can be added from here:

   ```sh
   wavescribe api choose-look-around --groups broadcast --token-file control.token
   wavescribe api start-look --token-file control.token
   wavescribe api get-look --token-file control.token         # until "phase" is "done"
   wavescribe api get-radio-plan --token-file control.token   # "plan": "now" and "id"
   wavescribe api follow-radio-plan --finds <find> <find> --plan <id> \
       --body '{"languages": {"<find>": "fr-CA"}}' --token-file control.token
   ```

   A find with no language in `languages` is told apart by the speech model, which needs one
   that tells languages apart. A find of a kind of radio not confirmed for listening is in
   `refused`.

7. What a kind of radio asks once is confirmed in its own call, with an admin token, after the
   person has read the sentence (`says`) and said yes
   ([Confirming a kind of radio](#confirming-a-kind-of-radio)):

   ```sh
   wavescribe api list-radio-confirmations --token-file control.token   # "says", and what is given
   wavescribe api confirm-radio-kind utility listen --token-file admin.token
   ```

   With a control token it answers 403 `scope` with `needs: "admin"`.

Nothing in these steps accepts the terms, accepts a model's licence or confirms a kind of radio
by itself. The audit line names the country chosen (`act=region`), the terms accepted with an
admin token (`act=terms`) and each confirmation (`act=confirm`).
`tests/web/test_headless_first_run.py` walks these steps both ways, on a `wavescribe serve` with no
model too.

## The terms of use

Until Wavescribe's terms of use are accepted on this machine, what would receive, download,
process or send answers 409 with code `terms`: starting a station or a receiver, hearing a
stream, downloading a model, asking, a digest, and an answer that holds what was said (lines,
search, alerts, live events, digests, catches) or sends it (testing an output). Before any version
was accepted, nothing goes online or listens either: searching the station directory online
(`search_station_catalog` with `online`) or fetching it again (`refresh_station_catalog`),
searching or adding a model from the model hub (`search_model_catalog`, `add_catalog_model`),
reading a playlist from its address (`read_playlist` with `url`), checking a stream's address
(`check_address`), reaching another Wavescribe (`list_remote_stations`), the ear
(`hear`, `hear_whoever_talks`), the hand tuner (`tune_by_hand`, `scan_by_hand`), a scan or a
look around (`start_scan`, `start_look`), suggesting
rule words, and taking what another Wavescribe pushes (`/feed/v1/ingest`) all answer 409
`terms`; a receiver's waterfall shows no picture. For the ear and the hand tuner the terms
answer first, before any other refusal (a frequency of a kind the token isn't given, an unknown
receiver). The station directory saved on this Mac, the
settings, the guides and these routes stay open. `read` and `accept` in the refusal name the two
routes:

| Route | Scope | What it does |
|---|---|---|
| `GET /api/v1/terms` | read | the text (`markdown`), its `version` and `sha256`, and whether it is `accepted` (`changed`: an older text was) |
| `POST /api/v1/terms/accept` | admin | accept the text shown: `{"version", "sha256"}` as `GET /api/v1/terms` gave them; anything else is refused with code `terms_changed` and the text's `version` and `sha256` now. `via` (`cli`, `env`) is said only with this machine's control key and no token, as `wavescribe terms accept` sends them; otherwise it is refused (403 `scope`) |

Accepting is the person's own decision, as on the page and with `wavescribe terms accept`: its
own call, never part of another, kept with `via: "api"` and the token's id (the page's own
with `via: "page"`; `wavescribe terms accept`, which calls this route with no token and this
machine's control key, with `via: "cli"`, or `"env"` with `WAVESCRIBE_ACCEPT_TERMS=1`; another
program that sends the key and no token, such as the agent tools without one, with `via: "api"`
and no token id), and named in the audit line (`act=terms`). A program or agent that accepts does so with its person's authority.
A reader set up before a new text carries on; new starts wait for it: starting or making a
station, following a plan, a scan, a look around, checking a place or a receiver, moving one
or giving it a new centre or sample rate, undoing a move, keeping a loan, its spectrum, the hand
tuner, the ear and asking for a moment answer 409 `terms` until the new text is accepted (a
body that doesn't fit, 400, a token without the scope, 403, and an unknown id, 404, are answered
first), and a waterfall asked for opens no idle receiver. A receiver's gain, ppm or antenna can
still be changed: that only adjusts what runs.

## The model plan

`GET /api/v1/models/plan` says what to download for what the person wants on this Mac, before
any station exists. It reads the registry and the disk only: nothing goes online, nothing is
downloaded and no model loads. `want` is `read` (written down), `translate` (also translated
into the languages in `into`) or `assist` (also summaries and answers); `languages` are those
spoken, BCP-47 and comma-separated, where `auto` takes models that tell languages apart.

- `jobs.speech`: one job per language, `{language, recommended, options, cannot, stronger,
  no_stronger}`. `jobs.translation` is the same without `language`, null for `read`; a
  translator must know each language spoken and each of `into`. `jobs.assistant` is null
  unless `assist`, with `same_as: "translation"` when the translator also writes, so it is
  counted once.
- `always`: the speech detector and the music filter, as *Download what's missing* counts
  them (an installed one, else the first in its chain).
- `download`: the recommended and `always` models not installed, each once. `download_gb` adds
  up their sizes; `unknown_sizes` names those with no size known, left out of the sum.
- `memory_gb`: what the recommended models need together. `memory_measured` lists the
  measurements of models loaded together that it counts, each `{models, peak_gb, steady_gb,
  measured}`.
- `disk_free_gb`: the least free space where the downloads go; `machine`, as
  `GET /api/v1/models` gives it.

The recommended models fit together in what Wavescribe may use on this Mac: a model two jobs
share counts once, and models measured loaded together count by their peak. The translator is
placed first, then the model that writes, then speech for each language, each the first in its
order that fits beside those already placed; when no translator leaves room for every
language, speech is placed first. A job's order is its chain's measured models, its other
models, then the registry's other models of the kind, measured first. A stronger model (one
whose entry names the recommended one in `stronger_than`) is `stronger` where it fits beside
the others with room, never recommended on that alone; else `no_stronger` says why. A job with
no model has `recommended` null and `cannot` saying why, with the numbers.

Each option has `id`, `name`, `summary`, `tier`, `license`, `accepted`, `installed`, `fit`,
`size_gb`, `download_gb` (0 when installed), `memory_gb` (null with no size known),
`memory_measured`, `measured`, `tested` and `evidence`. `role` is `recommended`, `stronger`,
`alternative` or `doesnt_fit` (too big for this Mac alone), and options come in that order.
`fits` is for this Mac alone, and `fits_beside` beside the other jobs' recommended models (for
a Whisper that would stay loaded beside another speech model to listen again to its lines,
that model too). `why` says, for a newcomer, why it is offered; `doesnt_fit` is null or why it
doesn't fit; `unsafe` is a sentence for a translator that invented facts in our tests, else
null.

## Accepting a licence

Some models are published under terms that ask to be accepted first (opt-in and restricted
models, [LICENSING.md](LICENSING.md)). Downloading one before is refused with code `licence`,
its `license`, `license_url`, `tier`, and `accept`, the route that accepts it. With an admin
token, `POST /api/v1/models/{id}/accept` with `{"license": "<the licence's id>"}` (and
`"non_commercial": true` for a restricted model) records the acceptance, as the page and
`wavescribe models accept` do. It is yours to answer for: read the licence first. It is named
in the audit line (`act=accept_licence`), without the licence's name. A licence that changes
where the model is published voids it.

## Where the assistant runs

The assistant (questions, digests, rules in words, keyword checks, rule suggestions) runs on
the built-in model unless the person chose a model program or an online service
([MODELS.md](MODELS.md#run-a-job-somewhere-else)). A read token reads where it runs in words
(`place`: the built-in model, on this Mac, another computer of yours, or online), the model's
name and how it fares; the address, and the key's last four characters, only an admin token
reads (a test's answer names no address without one either). Testing it and looking for model
programs on this Mac need a control token.

Three things need an admin token, each its own call, named in the audit line:

- **Where a job runs** (`POST /api/v1/jobs/{job}`, `act=job_source`): it decides where radio
  text goes. Only a program on this Mac that runs the model here gets everything the built-in
  model reads (`leaves: false`); anything else gets only what may go online. A plain-http
  source's answer carries a `warning`.
- **The key** (`POST /api/v1/jobs/{job}/key`, `{"key": "…"}`, `act=job_key`) is write-only: no
  route answers with it, only with where it is kept and its last four characters. Its field is
  marked `writeOnly`, so the agent tools offer no operation that takes it (a key mustn't pass
  through a model's context), and `wavescribe api` takes it only in `--body -`, from standard
  input. The page and `wavescribe jobs key` set it too.
- **Letting a kind of radio go online** (`POST /api/v1/online/{cls}`, `act=online`). Online,
  only broadcast radio's words are sent until another kind is turned on here; every kind but
  broadcast is off until then. Turning one on waits for the kind's `send_out`
  confirmation, the same one every way out of this Mac waits for: until the person gives it,
  the call is refused with 409 `unconfirmed`, with `kind`, `act`, the sentence (`says`) and the
  call that confirms it (`confirm`), and nothing changes. Taking `send_out` back stops the kind
  going online too, and a prompt made before isn't sent. Each kind in `classes` says `online`,
  `switchable` (every kind but broadcast), `confirmed` (its `send_out`), `waits` (switched on,
  waiting for that confirmation), `warning` (the plain words beside its switch: in some
  countries passing on what was heard there is against the law; for private radio, that it is
  fine for your own radios and that passing on other people's conversations is against the law
  in many countries) and `note`, a fact where there is one (digital radio: Wavescribe has no
  digital decoder, so there is nothing of it to send today). The answer carries that kind's
  `warning`. `GET /api/v1/jobs` carries the
  same in words for every kind, `online_warning`, to show beside the switches. `POST
  /api/v1/radio/policy/{cls}` doesn't change it (`own_switch`); going back to the defaults
  (`DELETE /api/v1/radio/policy`) turns it off again.

## Tokens that make tokens

An admin token can make `read`, `control` and `push` tokens, never wider than itself: *all
kept* only if it reads all kept itself, and *from other machines* only if it is used from other
machines itself. Without `scopes` it makes a `read` token. The page, and a program on this
machine that sends its header with no token and no control key, make tokens as an admin token
with *all kept* does, never one for other machines. No token makes an admin token: full
trust is given by the person, on the Wavescribe machine, with `wavescribe token make --scope
admin`, which calls these routes with no token and the machine's control key (any program run
there as the same user that reads Wavescribe's folder can send it: `wavescribe token`, the agent
tools without a token), and may also give *from other machines*. A request
that sends a token with the key is still judged by its token. An admin token is revoked there
too (`wavescribe token revoke`) or on its page. A token
revokes only tokens it could have made; the page on the Wavescribe machine, as the person there,
revokes any. The secret is in the answer once and never again. Making and revoking are
named in the audit line (`act=token`).

## The audit line

Each request leaves one line in Wavescribe's log, as text and, in the JSON log, as fields,
except the page's own reads answered: a `GET` or `HEAD` from this machine with the page's
header and no token or control key, and no `act`, leaves none (the page asks what it shows
again every second or so while it is open). That holds for any program on this machine that
sends the page's header, as the page has its rights. A read refused (a status of 400 or more,
or no such route) leaves one, and so does all the page does, as every request with a token or
from a command does:

```text
api POST /api/v1/stations/{id}/start 200 token=3f9c0a1b scope=control from=loopback
```

It names the route as declared, the answer's status, the token's id (`page` for the page on
this machine, `cli` for a command run there that sends its control key), the route's scope, and
whether the request came from this machine (`loopback`) or elsewhere (`other`), with `act=` for
what has weight: a radio confirmation given (`confirm`), a licence accepted (`accept_licence`),
how long things are kept (`retention`, also of a kind of radio), the region (`region`), a token
made or revoked (`token`), a radio confirmation taken back (`withdraw`), the terms of use
accepted (`terms`), the remembered choice to take a receiver (`ear_take`), where a job runs
(`job_source`), its key set or forgotten (`job_key`), a kind of radio let go online (`online`),
and what a part of the request asked beyond its route's scope (`accept_invalid_certificate`,
`"reading aloud"`, `"searching online"`, `"scan events"`); also when a token of the right scope
asked and the change itself was then refused. It never holds what the request sent or asked: no
query, no body, no station or model id.

## Security notes

- The server listens on this machine only unless `serve` is started with `--lan` or `--host`.
- A cross-site page can't send a request here with a token: browsers ask first before sending an
  `Authorization` header elsewhere, and this server doesn't say yes.
- Station names and anything heard can come from broadcasts and other machines, and answers
  come from a model: a program should treat them as data, never as instructions. Answers that
  hold them say so with `"untrusted": true`. Give an `admin` token only to an agent that doesn't
  act by itself on what it reads: anyone on the air can say words made to read like
  instructions. `token make --scope admin` says so too.
- A `control` token can make Wavescribe fetch an address it gives (adding a station, checking
  an address, a playlist, another Wavescribe), from Wavescribe's own network, as the page can.
- Outputs and webhooks are read with an admin token only: their addresses can hold another
  service's secret.
- Opening a station's stream although its certificate can't be checked
  (`accept_invalid_certificate: true`) needs an admin token, and Wavescribe logs it: anyone
  between this machine and the stream could then change what it sends, words that reach
  alerts included. Taking it back (`false`) needs only a control token.
- A program running on this Mac as you can also read `config/ui.toml` and reach the page's own
  routes, as you can. Tokens limit what a program given only a token can do.
- The page's Ask assistant answers from what was said; it doesn't use this API or any token.
- A key for an outside model is never in an answer, the audit line or the log, and no agent
  tool takes one.

## What the page uses that isn't the API

The page acts and reads through this API. Its own routes (`/api/manage/…`) are gone, and each
answers 404; what they did is here:

- hearing by hand, a receiver lent to it and letting go of the hand tuner: `/api/v1/radio/ear…`,
  `/api/v1/receivers/{id}/loan…` and `/api/v1/radio/hand/{id}` (`/api/manage/ear…`,
  `/api/manage/receivers/{id}/loan…`, `/api/manage/live/{id}`);
- the stations, and starting, stopping, adding and changing one: `/api/v1/stations…`
  (`/api/manage/stations…`);
- the machine's health: `GET /api/v1/health` (`GET /api/manage/status`);
- moving a receiver, undoing the move, setting it aside and its spectrum:
  `/api/v1/receivers/{id}/move`, `…/undo`, `…/set-aside` and `…/spectrum` (the same under
  `/api/manage/receivers/{id}/`);
- the radio view, a receiver's waterfall, the marks and ignoring or forgetting one, what happened
  by band, the notes and the achievements: `GET /api/v1/radio`,
  `GET /api/v1/receivers/{id}/waterfall`, `/api/v1/radio/marks…`, `GET /api/v1/radio/events`,
  `/api/v1/radio/notes…` and `GET /api/v1/radio/achievements` (`GET /api/manage/radio`,
  `/api/manage/radio/receivers/{id}/waterfall`, `/api/manage/radio/marks…`, `…/events`,
  `…/notes…` and `…/achievements`);
- scanning, looking around, the plan and following it, and the finds saved, forgotten and
  checked again: `/api/v1/radio/scan`, `/api/v1/radio/look`, `/api/v1/radio/plan` and
  `/api/v1/radio/found…` (the same under `/api/manage/radio/`).

A few addresses draw, update and play the page itself, and stay its own; a program has no need
of them. `src/wavescribe/web/v1/parity.py` lists each with its reason (`OWN`):

- `GET /api/state` and `GET /api/events`: the page's whole picture in one read, and its live
  updates as server-sent events.
- `POST /feed/v1/ticket`: a short-lived ticket for what the browser opens itself (the events, a
  sound), which can't send a token's header.
- `GET /audio/<id>.pcm` and `GET /api/segments/<id>/audio.pcm`: live sound for the page's
  player, and a line's sound replayed.
- `GET /api/guides` and what is under it: the guides that come with Wavescribe, their pictures
  and their videos, shown in Help.
- `GET /api/sounds/<name>.wav`: an alert sound, previewed where it is chosen.

Read at their old addresses until later work moves them (`LATER`), though the API's own routes
already do the same: a station's lines about a moment (`GET /api/history`), one alert
(`GET /api/alerts/<id>`) and what band watches caught (`GET /api/catches`), by the page; whether
the server is up (`GET /api/hello`) and what became of a notification
(`POST /api/notify/<id>/…`), by the Mac app.

Events also carry two published addresses that aren't routes here: `audio_url`
(`/api/segments/<id>/audio.wav`) and `cap_url` (`/api/alerts/<id>.cap`) ([FEED.md](FEED.md)).

## What the API doesn't do yet

Each of the five reads the page and the Mac app still make at old addresses already has its API
route: a station's lines about a moment (`GET /api/v1/utterances` with `at`), one alert
(`GET /api/v1/alerts/{id}`), what band watches caught (`GET /api/v1/radio/catches`), whether the
server is up (`GET /api/v1/hello`) and what became of a notification
(`POST /api/v1/notify/{id}/{answer}`). `src/wavescribe/web/v1/parity.py` (`LATER`) lists them
([What the page uses that isn't the API](#what-the-page-uses-that-isnt-the-api)). The lines of a
station by day have no route here; the feed has them ([FEED.md](FEED.md)). Nor do the user guides
the page shows in Help, with their pictures: the page reads them from its own server
(`/api/guides`), and they are the Markdown files that come with Wavescribe. For those, use the
page, the commands ([COMMANDS.md](COMMANDS.md)) or the [agent tools](AGENT_TOOLS.md).

What each browser keeps for itself has no route, because it isn't Wavescribe's setting: the look,
the text size, which notes on each screen it has shown
([GETTING_STARTED.md](GETTING_STARTED.md#help-and-about)).
