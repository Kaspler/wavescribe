# Architecture

How Wavescribe works. When the code changes, this file changes in the same commit. Measured
results are in [MEASUREMENTS.md](MEASUREMENTS.md).

## Pipeline

```
          ┌──────────── sources (one per station) ──────────────────────────┐
stream:   ffmpeg HTTP/HLS ─► PCM 16 kHz
radio:    rtl_sdr IQ (one pipe per dongle) ─► per station: WFM (+ RDS), NFM or AM ─► PCM 16 kHz
          └────────────────────────────┬─────────────────────────────────────┘
                                       ▼
                     segmenter: VAD → utterances (start, end, station)
                                       ▼
                     gate: speech or music, per utterance (songs stop here)
                                       ▼
                     wide FM: how hissy the utterance is (a line heard through hiss: weak)
                                       ▼
                ┌──── ASR worker (GPU, priority queue) → hallucination filter
                │       (a line in another language: Whisper listens again, after live work)
                ▼
     transcript (source language) ──► rules ──► alert ──► actions (notify, speak, log, webhooks)
                │                                 ▲
                ▼                                 │ checked translations for the alert
     translation worker (primary language live; others for alerts and on demand)
                │
                ▼
     SQLite (FTS5) ◄── web page (local, LAN read-only) / text feed / CLI search
```

## Components

Each interface is a Python protocol with one or more implementations:

| Interface | Responsibility | Implementations |
|---|---|---|
| `AudioSource` | PCM 16 kHz mono chunks with timestamps for one station, and its health (connected, reconnects, last data; for radio also signal level and ADC clipping) | `StreamSource` (an ffmpeg subprocess given no TLS option, nor are the station checks' ffmpeg and ffprobe runs (`stream.web_options`): ffmpeg refuses an input when an option it was given is used by nothing, as a TLS one is on plain http or https that redirects to http; whether an https certificate is checked is ffmpeg's own default, yes from version 9 (`stream.checks_certificates`, which `/api/manage/status` `certificates`, Health and `doctor` report); a station whose invalid certificate its user allowed (`accept_invalid_certificate`, per station, off by default, never in `[defaults]`; in the stations file, or `POST /api/manage/stations/<id>`, and in each station of `GET /api/manage/stations`; a change through the page's API is logged as `station_certificate`) gets `-tls_verify 0` on its own ffmpeg, dropped for good when ffmpeg refuses it as used by nothing, after which the stream opens again at once; an HLS stream's pieces, and an https address that sends ffmpeg on to plain http, are checked all the same; a failure on a certificate leads its `error` with what was wrong in plain words and the two ways on (`ffmpeg_error`, `CERTIFICATE_SAYS`), and `status()` gives the kind as the station's `certificate` (`untrusted`, `expired`, `wrong_name`, or `invalid` where ffmpeg doesn't say which); it reconnects http(s) streams with a backoff that resets after 30 s of audio, logging one warning per try with ffmpeg's reason, which its health keeps as `error` with what to check until audio comes; it reads a file once, and paces a stream to real time: it reads ffmpeg as fast as it writes and releases 0.512 s chunks at real time; audio that comes late moves the schedule on, and audio held longer than needed (at least 6 s in hand all through a 30 s window, or over 60 s at all) is let go at once, so a burst adds no lasting delay and nothing is dropped; on the example stations the hold settles at 2–3 s for Icecast and one segment for HLS, and `source_pace` logs each let-go), `SdrChannelSource` (fed by a shared `RtlSdrDevice`, demodulated in `dsp/`); `open_source()` picks the station's dongle when it has one, else its stream |
| SDR device | Owns one dongle: tuning, manual gain, sample rate; fans IQ out to its channels | `RtlSdrDevice` (an `rtl_sdr` subprocess pipe, shared per serial), `SpectrumMonitor` (a dongle running with no station, for its spectrum) |
| `Gate` | Whether a finished utterance is speech worth transcribing or music | `YamnetGate` (YAMNet on LiteRT, CPU) |
| `Segmenter` | Turns speech into utterances of about 2–20 s | `VadSegmenter` driven by `SileroVad` (Silero's ONNX model on onnxruntime; no torch) |
| `Transcriber` | utterance → text + language + confidence | `ParakeetMlx` (default for European languages), `MlxAudioTranscriber` (Whisper, Qwen3-ASR, Voxtral, Nemotron through mlx-audio) |
| Filter | Checks ASR output before anything else sees it (`check_transcript()` in `asr/checks.py`). **Drops** what can't be speech: over 35 chars/s, a zlib ratio above 2.4, or a phrase repeated 4+ times over 40% of the words with fewer than three other words beside it; and a line that is nothing but what models write over silence and music, subtitle credits and video sign-offs ("Thanks for watching!", "Untertitel im Auftrag des ZDF", "字幕由Amara.org社区提供"), from `asr/junk.toml`, which lists them for many languages and applies every one to every station (ignoring case, accents and punctuation; anything else said keeps the line). A repeated phrase inside a message ("Atención, atención, atención, atención. Evacuen…") is kept and flagged `repetition`. A dropped loop is still read by the keyword rules; a hit is kept as a low alert and never announced. **Flags** text clearly in another language than the station's (py3langid, ≥ 20 characters, p(station language) < 0.05): kept, stored with the flag, shown dimmed. **Re-check** (`asr/recheck.py`): when a Whisper model that covers the station's language is installed and the station isn't transcribed by Whisper already, Whisper's language identification listens to a flagged line's audio again. If it hears the station's language, Whisper transcribes the line in that language and, if its text passes these checks, it replaces the flagged text (model: the Whisper's id, flags: `rechecked`); if it hears another language, the line stays as it was, with `rechecked` added. Re-checks run on the ASR thread behind every live utterance; at most 3 per station and 8 in all wait, one that waited over 60 s is skipped, and a line that finds no room stays flagged (`recheck_skipped` in the log). With no such Whisper installed nothing changes, and one log line at start names the model that would do it. The re-check has a switch, on by default (`Rechecker.on`; `[asr] recheck = false` in `config/ui.toml`, `asr.recheck.wanted`; `GET`/`POST /api/manage/recheck` `{on}` and `recheck` in `GET /api/manage/models`, both `{on, model, waiting, replaced, kept, skipped}`; `on` in the pipeline status's `rechecks`): off, `model_for` gives no Whisper, so none is preloaded, offered a line or wanted by a running station, and one loaded is unloaded as idle (`ASR_IDLE_UNLOAD_S`). **The alert watchlist never goes into the ASR prompt** | — |
| Weak signal | Flags a broadcast FM line heard through hiss (`radio/weak.py`). Wide FM has no squelch, so a station only just above the noise still comes out as speech, and the speech model writes it down as plausible sentences with the wrong words; on a synthetic English news script sent as FM, about 370 such lines an hour were stored at a carrier-to-noise ratio of −3 to −1 dB, and at 0 dB a line still turned "journeys" into "burning". Neither the gate's score nor `signal_db` told them from clean lines; the utterance's own hiss does (`hearing.hiss_db`: the quietest tenth of its 6–7.5 kHz band over its median power, −14.6 to −11.6 dB for every line from −3 to 0 dB, −24.4 dB and quieter from 5 dB up, about −50 dB for the clean script; MEASUREMENTS.md). So `Pipeline._gate_and_enqueue` measures each utterance that passed the gate, for a station tuned in wide FM through a receiver (not a watch), once (`Utterance.hiss_db`), and `_hear` adds the flag `weak` to its result when it reads at or over `HISS_ON_DB` (−21 dB; about 1 ms per utterance); the `utterance` log line carries `hiss_db` and `weak`. Streams, NFM and AM (which have a squelch) are never measured. The line is kept and shown with a quiet "weak signal" mark; its rule matches raise at most a `low` alert (`rules.cap_weak`, for keyword and LLM rules alike), whose `reason` says "weak signal: capped at low" until a line heard clearly raises it; a re-check that replaces its text keeps the flag; digests and Ask leave such lines out and say how many (`counts.weak`, the digest's `notice`, Ask's `plan.weak`) | — |
| `Translator` | text → text in a target language | `LlmTranslator` (Qwen3.5 through mlx-lm, the default; TranslateGemma opt-in), `MadladTranslator` (MADLAD-400 through CTranslate2, CPU, the fallback) |
| Reply check | Keeps only a reply that translates the line (`check_reply()` in `translate/checks.py`), for station lines and alert translations alike. The prompt gives the model one fixed reply for text it can't translate, `[[untranslatable]]`; a reply that carries it is no translation (`declined`). Shape, in any language: a reply of several lines to a line of one keeps the one line that translates, after a heading ("Here is the translation:") and notes are cut, and is no translation when none or two are left (`remark`); a reply that is only a bracketed note, to a line without brackets, is a `remark`; a reply longer than 3 times its original plus 30 characters (a character of a script written without spaces counting 3) is `too_long`. Wording, only in the languages of `translate/remarks.toml` (German, English, Spanish, French, Portuguese, Ukrainian): a reply that talks about recognition errors, the source text or translating it is a `remark`, unless the line itself says such things; and a bracketed part worded as a note ("[missing word]", "(possibly a misrecognition)") is cut out and the rest kept. Other brackets stay: they are mostly the speaker's aside, an abbreviation, or a word the translator filled in. A reply that fails is never re-asked or repaired: the line keeps its words alone, with the flag `untranslated:<target>:<why>` (`declined`, `remark`, `too_long`, `empty`, or `failed` when the model raised), and it counts in `dropped` (not as the machine falling behind) | — |
| Rules | Evaluate source-language text and emit hits (`rules/`) | `KeywordRule` in a `RuleSet` (per-language packs or the rule's own terms per language, regular expressions, a station filter, `verify` and `unverified`); `LlmRule` checked by `LlmRuleChecker` (below); `SilenceRule` and `TrafficRule`, about a station rather than its words, checked by `StationWatch` (`alerts/watch.py`) on `Pipeline.status` |
| `Actions` | Deliver an alert (`alerts/actions.py`) | `MacActions`: `notify` (a macOS notification through `osascript`: with one of Wavescribe's own sounds, `alerts/sound.py`, posted silently and the WAV played through `afplay`; with `system`, the Mac's sound, Glass or the one `[delivery] notify_sound` names; the sound from the `sound` setting and the severity, none below high), `speak:<lang>` (macOS `say`, one voice per language), `log` (an `alert` line at info level: an alert is the program working, a warning is something to fix; the console shows it with `-v`); `LogOnlyActions` elsewhere. Under `serve` they pass through `alerts/notify.py`: a program on this machine that asked for `notify` on the live feed shows the notifications and answers for each, and the platform's actions post those it doesn't (docs/FEED.md). Webhooks go through `Outputs` |
| `Outputs` | Push events to URLs the user configured (`outputs.py`) | Webhooks and live pushes, filtered by event (alert, utterance), rule, minimum severity and station, with the translations chosen; JSON (`events.py`, the same shape as the pull feed), CAP 1.2, plain text, or an alert as one line of at most `max_bytes` bytes of UTF-8 (`as_line`, cut between whole characters); the `ntfy` kind, a webhook to an ntfy topic whose `Title`, `Priority` and `Tags` headers come from each alert; the `mesh` kind (experimental, `mesh.py`), which runs the `meshtastic` program (GPL, a subprocess) for each alert: a direct message to one node with `--ack`, one try per round (the node sends a direct message again itself), read as acknowledged, not acknowledged (sent again later, waits from `min_gap_s` doubling to 30 min) or not sent, and paced per attached node by `mesh.Pacer`, a floor (`min_gap_s`) and a cap per 24 hours (`daily_cap`) counted from the delivery log, so through a restart; utterances batched per `batch_s`; alerts at once with six tries over about a minute, utterances three (network errors, 408/425/429, 5xx), then they wait at the head of the bounded queue and go again every 5 to 60 s until the other end is back; an alert that hasn't got there is also a row in the store's `outbox`, written before the first try and deleted after the delivery, so the next run sends what a restart or crash left (at least once: each alert delivery carries the same random id on every try, `X-Wavescribe-Delivery` and the JSON's `delivery_id`), and it is given up when older than the output's `alert_max_age_hours` (24, at most 168); utterances, and everything under `--no-store`, wait in memory only; an HMAC-SHA256 signature when a secret is set; never a redirect followed (`httpclient.py`, as for remote stations and `follow`: a 3xx is a failed delivery, so headers and signature go nowhere else); one thread and a bounded queue per output; every request logged to the `deliveries` table |
| `Store` | Persistence, search and the speech audio archive | `Store` (`store.py`: SQLite with FTS5 trigram search) and `AudioArchive` (Opus through an ffmpeg subprocess) |
| `Asker` | Answers a question about what was said (`ask.py`) | The translation LLM plans a search (stations, time range, words in the translation and station languages), FTS5 finds excerpts, and the LLM answers in the question's language citing them as [n]. Runs on the translation thread through `Pipeline.request_llm` |
| `Digester` | A few points the local model picked out of what some stations said over a time, or what one is on about now (`digest/`) | Selects what was said (no songs, idents or repeats; a fair share per station), the translation LLM writes points citing [n], one call at a time through `Pipeline.request_llm`, behind live translation (for two minutes at most, then in turns with it) and ahead of the LLM rules' passes, giving way between tokens to alerts and questions; digests asked for meanwhile wait in line; `Speaker` reads them aloud through the alerts' `Actions`, stopped at once by an alert or Stop; `Scheduler` makes them on the clock (`[digest]` in `alerts.toml`, or the page's in its place); a digest is cancelled by its request id through the same give-way path |
| Assistant | Where the assistant's jobs run (`outside/`) | `Assistant` (`outside/assistant.py`) takes the pipeline LLM queue's calls (`request_llm`, `llm_waiting`, `llm_line`, `llm_spent`), so `Asker`, `Digester`, `LlmRuleChecker` and rule suggestions hand it their jobs as they did the pipeline. Built in (the default), every job goes to `Pipeline.request_llm` unchanged. With `[jobs.assistant]` in `config/ui.toml` set to `program` or `online`, a job of the assistant's kinds (`ask`, `digest`, `llm-rules`, `verify`, `suggest`) runs on its own thread with `OutsideLlm`, whose `complete()` goes through `outside/client.py`: the common chat request format (`/chat/completions`, `/models`) over `httpclient` (no redirect, the system trust store for https, never a proxy for plain http or loopback, no key over plain http except to loopback), answers read with `read1` in bounded pieces, lines bounded (`max_line`), the whole answer bounded in size and in time (`Limits.answer_s`), two tries more on a busy or failing answer, a leading `<think>` block and any reasoning field dropped, and error text `scrub`bed of the key and any word sharing eight characters with it before it is cut short; how known programs differ (port, extra request fields, `remote_list`) is `outside/programs.toml`. `JobSource.leaves` (anything but a loopback `program` whose model runs here; an `online` source leaves even at a loopback address) is the one gate: `Assistant.gate()` returns a `Gate` (`outside/gate.py`) of `bandplan.online_exports` (broadcast, plus the classes whose `Policy.online` is on and whose `send_out` is confirmed; off by default for every kind but broadcast) and the assistant's change count (`changed()`, bumped by a source change and the online switch). `JobSource.where` (`built_in`, `program`, `online`) is only the wording: `mine` is accepted only for a private-network address (`is_private`: RFC 1918, ULA, link-local, `.local`; never a cloud metadata address, `NOT_PRIVATE`, nor an IP literal with a trailing dot, which `check_address` refuses), and a model the program runs elsewhere (`remote`: an Ollama cloud name, or, for a program on this Mac only, `_confirmable`, its `/api/tags` row: `local`, `remote`, or `unconfirmed` when the row or the list is missing, which counts as remote, `remote_why`; asked at most every `REMOTE_CHECK_S`, and when the source is set, `check_where`) is online. `Asker` and `Digester` narrow what their prompts hold with `Gate.exports` where they choose lines (Ask's done event lists the stations `left_out` and drops earlier answers from the history when any is; a digest lists them in `unread` and counts `kept_here`) and call the model `under` the gate; at each call `Assistant._hold` keeps a prompt here whose gate is missing, from before a change, or wider than what may go online now, and a rule check (`llm-rules`, `verify`, each naming its station) whose station may not go online now: the built-in model answers it, or nothing does (`held`, `kept_here`); never sent. A failed call falls back to the built-in model through a `request_llm` job whose result it waits for (`fallback = "built_in"`), the outside source tried again after `RETRY_S` (60 s); a source that leaves this Mac counts as failed while the terms of use's `send` gate holds (`terms.terms_needed`, as for outputs). Answers carry `where` and, kept with them as they were made, `place` (`outside.source.PLACES`: `built_in`, `this_mac`, `own_computer`, `online`), `place_words` and `leaves`: Ask's `done` event, a kept summary's details, an alert an LLM made or checked (`alerts.place`, schema 17); never an address. The hub's status carries `jobs` (`Assistant.brief()`, no address); `/api/v1/jobs` gives a token without admin `manage.for_reader` (`place` and its words, the model, the state; no address, key or host). The key is in `outside/keys.py`: the Keychain through `/usr/bin/security` (the key on its standard input), an owner-only `config/keys/<job>.key` (written through a new `O_EXCL | O_NOFOLLOW` file, then moved), or `WAVESCRIBE_KEY_<JOB>` read once, taken out of the environment and tied to the host the job had at the start (`start_hosts`); it is only ever in the Authorization header, taken out of any error that repeats it, and no route reads it back. Control: `GET /api/manage/jobs`, `POST /api/manage/jobs/<job>`, `POST`/`DELETE /api/manage/jobs/<job>/key`, `POST /api/manage/jobs/<job>/test`, `POST /api/manage/online/<class>`, `POST /api/manage/programs/look` (`outside/manage.py`, each change logged without the key), and in `/api/v1` (`web/v1/jobs.py`: `get_jobs` read; `test_job`, `look_for_programs` control; `set_job`, `set_job_key`, `forget_job_key`, `set_online_class` admin, each named in the audit line); `wavescribe jobs`. The key's field is `writeOnly`: `wavescribe mcp` offers no operation that takes such a field, and `wavescribe api` gives it no option and takes it only from `--body -`. `RadioService.set_policy` refuses `online` except from its own switch (`own_switch`) |
| `ModelRegistry` | Merges the tracked `models.toml` (default, opt-in and restricted tiers) with the private `config/models.local.toml` (bring-your-own). Downloads only through `models fetch`, with licence acceptance. **Licence gate:** chains skip an opt-in or restricted model with no acceptance record in `data/licenses-accepted.json` (licence id, URL, tier, revision, non-commercial acknowledgement, timestamp), and naming one explicitly (`--asr`, `--translator`) fails with the command that accepts it. A licence change upstream voids the record. Restricted models in use are announced at start and on the page. `models fetch` writes `data/THIRD_PARTY_MODELS.md`. Around each download (`modelfetch.py`): the total and a free-disk check first; the download in a thread of its own, so Ctrl-C and SIGTERM stop the command at once (the library's worker threads can't be interrupted, so the process leaves without them and removes the part-files they were writing); a failure as one sentence. A Hugging Face file of 100 MB or more, and a model from a URL with a checksum, download into a part-file of Wavescribe's own (`partfiles.py`, locked while it is written) that the next run continues with an HTTP range request and checks against its sha256 before installing it; a part-file nobody continues (unwritten for a week, or of a file the pinned revision doesn't have) is removed, and `models remove` removes a model's. The downloads Wavescribe makes itself check certificates against the system trust store (`httpclient.trust_store`, the truststore package), as the Hugging Face library's client does. `models remove` (`modelremove.py`) deletes what a model put on disk through the library's own cache code (`scan_cache_dir` and its deletion plans), so a file in the cache-wide shared store goes only when nothing else links to it; it touches only the repository and revision the registry pins, and of that revision only the files the registry asks for when another program added others; a model from a URL goes with its folder under `models/`, and a `local:` model is never removed. On the page (`downloads.py`) each download is `models fetch` in a child process; its Stop (`POST /api/manage/models/<id>/stop`) ends the child with SIGTERM, as Ctrl-C does, and kills it 5 s later if it is still there: Wavescribe's part-files stay for the next download, which continues them and checks their sha256, and the library's, which nothing continues (the library names each after the process that wrote it), go; after a kill the page removes them itself, except those that were there before the download began. The page's Remove (`GET`/`POST /api/manage/models/<id>/remove`, `App.remove_model`) asks first with the bytes it frees, and refuses (`in_use`, with the `stations`) a model that a running station uses right now (`Pipeline.models_in_use`: its speech model, re-checking Whisper, speech detector, music filter and, when it is translated, its translator; a station only listened to uses none), that the shared translator has loaded, or that is being downloaded (`downloading`); after a removal nothing plans to use it (`App.models_removed`: the detector, filter and translator move to the next installed model or to none, and its stations are planned afresh). `models remove` goes through the page's route while `serve` holds the home, and refuses while `listen` does. A folder under `models/` that holds the Hugging Face cache, or is in it, is never removed whole. Before a click, each model not installed carries what is left to download (`modelfetch.to_download`: its size less what its folder holds) and the free space on that disk, and a download the disk has no room for is refused before it starts (`no_room_on_page`); while one runs, its speed is measured over the last 20 s of looks and the time left follows from it, never from a guess. A download that stopped (Stop, or Wavescribe quit) keeps what it finished and its part-files, and the page says so after a restart ("2.1 of 5.5 GB downloaded", with Continue sized to what is left, and Remove): `modelfetch.model_bytes` counts each file once through the cache's links, and leaves out the library's part-files, which nothing continues (`cut_bytes`, said plainly), and the files only another revision uses | `ModelRegistry` (`registry.py`) |
| Languages | A station's BCP-47 code picks its ASR model (the registry's chain), keyword pack (`config/keywords/<lang>.toml`), voice and translation targets; LLM prompts name languages from CLDR (`language_name()` in `languages.py`), never bare codes, which are ambiguous | — |

## Where files live: the home

Everything a Wavescribe reads and writes, except the Hugging Face cache, is in its **home**:
`config/` (the stations file, `alerts.toml`, `keywords/`, `ui.toml`, `models.local.toml`,
`models.catalog.toml`), `data/` (the store, the audio kept, logs, the radio catalogue, the
licences accepted, the control key) and `models/` (models from a URL). The home is `--home DIR`,
else `$WAVESCRIBE_HOME`, else the folder the command was started in (`home.py`). `cli.main`
settles it once, before anything reads or writes a file or starts a thread:

1. every path option on the command line is already absolute against the folder the command
   was started in (`home.given_path`, the parser's type for each of them; `listen --source`
   keeps an address as it is);
2. relative paths in the environment that Wavescribe or its libraries read (`home.PATH_VARS`:
   `WAVESCRIBE_MODELS_DIR`, the Hugging Face cache variables, certificate files, `TMPDIR`) are
   made absolute the same way;
3. the home is made when it is missing, the process changes into it, and `WAVESCRIBE_HOME` is set
   to it, resolved, for the programs Wavescribe starts (a model download from the page).

The modules keep their relative paths (`config/…`, `data/…`), which then point into the home,
and nothing passes the home around; `invocation.typed()` tells a Wavescribe folder from an
installed package by the package's own location, so the change of folder doesn't touch it.
Relative paths inside the home's files (a `local:` model) count from the home; the page takes
no relative path (a mesh output's `command` is a program's name or an absolute path).

**Examples.** `config/*.example.toml` and `config/keywords/*.example.toml` are tracked once, in
`config/`, and the wheel carries them in `wavescribe/examples/` (`hatch_build.py` works them out
as it is built, from the files git tracks). Where a home has no alert rules of its own, they
come from the home's `config/` example, else from the package's copy (`home.example`,
`home.packaged`; in a Wavescribe folder the package's copy is its `config/`). Keyword packs are
taken language by language: each comes from the first folder that has one, of `keywords/`
beside the alerts file, the home's `config/keywords/` and the package's copy, always last
(`alerts._packs_dirs`, `RuleSet.load`); within a folder, `<lang>.toml` wins over
`<lang>.example.toml`.

**Guides.** The user guides are listed once, in `guides.py` (`GUIDES`: eleven tracked files of
`docs/`, each for an audience). The wheel carries them in `wavescribe/docs/` (`hatch_build.py`,
with any image they show), and they are read from there, else from `docs/` in a Wavescribe
folder, as the examples are. The server serves them read-only at `/api/guides` (FEED.md), with
their `##` and `###` sections under GitHub's anchors, each file read once per change. Nothing
else in `docs/` is listed, packaged or served.

**Screen videos.** The short videos beside each screen's note (`guide_videos.py`) are listed by
a manifest in the package (`MANIFEST`, `guide_videos.toml`), made with the version and pinned by
sha256 as `models.toml` pins revisions, so nothing is fetched to list them; without one, none is
offered. Two folders hold them: the one that comes with Wavescribe (`WAVESCRIBE_GUIDE_VIDEOS`,
used when it is an existing folder, never written to) and the downloaded copy
(`data/guides/videos`). A file counts in either only as a regular file, not a link, whose
checksum matches (worked out once per file as it is on disk), so another version's folder shows
as not installed. The set downloads as one model does (`downloads.Downloads` with its own child,
`guides videos download`, through a one-entry `SetRegistry`): progress, Stop, the room check,
the terms of use and the same failure sentences; each file through `registry.fetch_pinned`
(a part-file continued with a range request, installed only once its sha256 matches), over
https only, redirects included, with a plain client name. The server serves only a listed,
checked file at `/api/guides/video/<screen>.<mp4|vtt|jpg>`, opened without following a link
and checked again, with a fixed content type, whole or one byte range (several or a malformed
one are answered whole, one past the end 416). Listing and serving read only this Mac's files
(tests/test_no_outside_call.py).

**A home starts with no stations.** The stations file is never replaced by its example
(a first start would then listen to stations nobody chose). `config.read_stations`
reads `--config` (which must exist) or `config/stations.toml`, and a home without that file
gets an empty base: no stations, receivers or `[defaults]`. A stations file with no
`[[station]]` is the same. The page's stations (`config/ui.toml`) are laid over the base as
always (`settings.effective_config`), by `serve`, `listen`, `record`, the `--json` output of
`search` and `alerts`, `radio`, `service install` and `doctor`. `serve` runs with none, and the
page opens on its first screen (*What do you want to hear?*: Internet, or Radio, which says
whether a receiver is set up, or how many are plugged in and not in use); `listen` with none
says how to add one and exits with code 2; `doctor` says there are none yet as information.
The example stations file stays, to copy (`config.no_stations_hint` names it).

**One runner per home.** `serve`, `listen`, `radio tune` and `radio watch` (marked
`@home.holds`) hold an exclusive `flock` on `data/wavescribe.lock` while they run. The file holds
JSON: `pid`, `command`, `home` (absolute, resolved) and, once the page answers, `url`. A second
one on the same home reads it and exits with code 3 before loading anything; the lock goes with
the process, however it ends, and a clean stop empties the file. The other commands take no lock
and run beside it; `service install` refuses a home another `serve` holds, since the service
would stop at every start.

**Started by another program.** `serve` writes the ready file (`ready.py`; `--ready-file`, by
default `data/serve.json`) once the page's socket listens, before the models load: the app, its
version, the pid, the address, the home and when it started. It is written to a temporary file
(mode 0600) and renamed into place, so a reader never sees half of one. Every stop that runs
serve's cleanup removes it once the page no longer listens, and only while it still names this
process. `--parent-pid` follows a process (kqueue's `NOTE_EXIT` on macOS, a check once a second
elsewhere): when it ends, serve sends itself SIGTERM and runs the same cleanup, with exit code 0.
First it points its standard output and error at /dev/null (`cli.quiet_console`): that process
may have read them through pipes that are broken now, and a write to one would fail. SIGTERM
does the same for an output nobody reads any more; the log file keeps everything. One that has
ended already stops serve before the home is entered. `GET /api/hello` gives the
ready file's fields and how things stand: `state` is `paused`, `loading` (models not loaded),
`problem` (the disk too full to keep what is heard, `Store.cant_keep`, said before anything
else; a running station down or reconnecting, by the Health tab's rule,
`server.trouble`; the language model stuck inside a call, no word and nothing finished for
`STUCK_S`, `server.stuck_model` from the pipeline's `models.stuck`, which only a restart frees;
a model that couldn't be loaded, why in plain words and when it is tried
again, `server.not_loaded` from the pipeline's `models.retry`, `modelload.Backoff`; or no
station running while kept radio stations wait for a receiver, with
their `waiting_why` sentence, `WebHub.waiting`; or a receiver set up whose serial another dongle
on USB has too, `RadioService.shared_words`, from the USB registry reading `holders.Held.shared`
at most a minute old, read only once a receiver is set up; adding a receiver by such a serial
succeeds, its answer carrying the same sentence as `warning`, `RadioService.shared_warning`) or `listening`, as every hub status (the page's
`/api/state` and `status` events) and `/api/manage/status` say them too. `WebHub.condition`
holds `condition_now` per viewer: a problem is said once it has lasted `PROBLEM_AFTER_S` (5 s)
and stays, its sentence as it is now, until gone `PROBLEM_CLEAR_S` (2 s); `downloads`
(`Downloads.summary`, in every hub status too) is the model downloads, which the feed's status event says at once when one starts, ends or
fails, and every 3 s while one runs (docs/FEED.md).

**Files that can't be read at start** (`damaged.py`). The rest still starts. A file a person
writes (the stations file, alerts.toml, models.local.toml) is never moved or rewritten: serve
starts without what it holds (for alerts.toml, the example's rules stand in) and
`damaged.by_hand` says which file and which line; until it is corrected (read again at the next
start) it is the hub's `problem`, after a full disk's. A file Wavescribe writes (config/ui.toml,
data/licenses-accepted.json, config/models.catalog.toml, the radio's catalogue and spurs) is
set aside as a dated copy beside it and started afresh, always the cautious side (no licence,
term or confirmation counts as given); `damaged.set_aside` names the copy. Both are logged
once (`file_damaged`), printed as serve starts, and listed as `damaged_files` in every hub
status and in Health (`/api/manage/status`, `/api/v1/health`), each with its file in words
(`name`) and what starting it afresh asks again (`asks_again`: `setup`, `terms`,
`confirmations`, `licences`; config/ui.toml the first three, the licences file the last), so
the page can lead there.

**A full disk.** A store write that fails for want of space (SQLite's `SQLITE_FULL`, or
`ENOSPC`) raises `DiskFull` inside the store, and the writes the pipeline, the watches and the
alerts make leave that line out quietly: what was heard is still shown, alerts still go out,
and only the record is lost. Sound that ffmpeg couldn't write for want of space leaves no half
file. Either is logged once (`cant_keep`, with its sentence) and said by `Store.cant_keep`:
`words` (nothing new is kept) or `sound` alone, with what to do; it is the hub's `problem`, so
the header, Health (`store.cant_keep` too), `/api/hello` and `/api/v1/status` say it. It ends at
the next write that works, or as soon as the data folder's disk has `FREE_AGAIN_BYTES` (100 MB)
free (`keeping_again`).

**A disk that can't be reached.** A store write that fails because the data folder's disk is
gone (SQLite's `SQLITE_IOERR`, or `EIO`, `ENXIO`, `ENODEV`: unplugged, or failing) raises
`DiskGone`, a `DiskFull`, so the same writes leave their line out the same way and it is said
the same way, in its own sentence (`GONE_SAID`: plug it back in, then stop and start again).
Free space doesn't end it, since SQLite's open files stay dead after the disk comes back; a
write that works does. The log file says once on the terminal that it can't be written, not a
traceback for each line, and the home's lock file stops being written to without stopping
anything. At start, a data folder that can't be used is refused before anything else in one
sentence with its folder (`home.FolderUnusable`, `folder_problem`: `read_only`, `no_disk`,
`full`, `other`), by the home's lock, by the store and by serve's ready file; a `--home` on a
disk that isn't plugged in says so (`home.enter`).

**Pausing** (`App.pause`, `POST /api/pause`) stops every local station, band watch and remote
station, closes the receivers tuned by hand (`/api/manage/live`), the spectrum watches, what
*Hear it* plays (Radio's ear, Internet's trials) and a scan, and waits for the receivers to be
let go; the pipeline keeps its models (`Pipeline.keep_models`). What was running is held in
memory, and starts and stops from the page while paused change that list and the saved run
list, not the pipeline; a scan or the hand tuner letting go of a receiver hands what it had
stopped to the same list (`App.hold_for_resume`). `App.resume` starts the list again: the
receivers tuned by hand at their tuning, the spectrum watches, then the stations.

## Process model

One process with threads. Each station has a source thread (an ffmpeg subprocess, or a channel
of a dongle's shared `rtl_sdr` pipe, plus the VAD), one ASR thread owns the MLX speech model and
works through a priority queue (station priority, then arrival; Whisper's re-checks of lines heard in another language after all of them), and one translation thread
owns the translator and the LLM jobs (alert translations first, then the checks of keyword
matches, then questions, then the continuous backlog, then a digest's calls, then the LLM
rules' passes; the last two wait a bounded time, see Overload). Each thread loads its model itself, because MLX arrays are bound
to the thread that created them. The translation thread waits until the ASR models are loaded:
loading two backends at once races on shared imports (mlx-audio and mlx-lm both import
transformers). Utterances from a station that is already in every target language skip the
translation queue, and a run in which no station needs translating loads no translator.

**Models load on demand.** The plan resolves an ASR model for every configured
station (a station's own choice from the page, else the first installed model of the chain for
its language) and the translator, but nothing loads until a running station needs it: the
starting stations' ASR models load before their audio is queued, a station started later loads
its model ahead of its first utterance, and the translator loads on the first utterance that
needs translating, the first alert translation, question or LLM rule. One lock serialises every
load, across both threads. The Whisper that re-checks a station's lines heard in another
language loads with the station, before its audio is read, and counts as in use while the
station runs. An ASR model no running station uses is unloaded after five idle
minutes (Whisper alone is ~1.6 GB). MLX keeps the memory it frees, to hand out again: each MLX
backend holds that cache to 1 GB before its first load (`mlxmem.limit_cache`, once per process;
`WAVESCRIBE_MLX_CACHE_GB` sets another size, `default` keeps MLX's own), and the pipeline clears
it before and after every load, so a load never stacks on it, and whenever it drops a model
(MEASUREMENTS.md). Stations can be added, changed and deleted while the
pipeline runs: name, language, priority and translation languages change in place for the next
utterance; a new URL, device or frequency restarts the station's source. Lines already waiting
for translation are translated as the station is when their turn comes (its languages and its
translator), so a language removed meanwhile is left out and the others are kept.

**Per-station switches.** `transcribe = false` makes a station listen-only: its
audio reaches the page, nothing else. It needs no model at all, not even the VAD
(`plan_available` leaves it out, and `Plan.vad` may be `None` on a new install), so a user can
listen before downloading anything. `translate = false` keeps the text and drops the
translations (`translation_targets` is empty; `translate_to` is kept for when it's switched back
on). Both switch per audio chunk in `Pipeline._capture`: going listen-only flushes what was being
said and drops the segmenter, and switching back makes a new one, so the source never restarts.
`mt_model` gives a station its own translator (`Plan.mt_station`, `translator_for()`); the
translation thread loads it on its first job and unloads it after 15 idle minutes, while the
shared translator serves everything else. A station that should be transcribed but
whose models aren't downloaded plays without text meanwhile (`App.listen_only`, with the reason;
the pipeline gets a copy with `transcribe` off); `App.models_changed()`, called when a page
download finishes, re-plans those and switches a running one to transcribing. It also gives the
run the model that writes (`mlx-lm`) once that is downloaded and first in the translators'
order while the run translates with one that only translates, unless `--translator` chose one
for the whole run (`App._writer_arrived`): Summary and Ask, which offer that model in place
(`reading/LlmOffer.tsx`), work at once, without a restart. The page can also
start a station listen-only for one run, without changing its saved mode:
`POST /api/manage/stations/<id>/start` with `{"listen_only": true}` (`App.listen_only_run`, a
copy with `transcribe` off again). It holds through edits, retunes and scans that pause the
station; stopping the station, starting it again without the flag (also while it runs: it
switches back in place), or the next `serve` returns it to its saved mode. The station's
`listen_only_run` in `/api/state` and `/api/manage/stations` says so; `transcribe` stays the
saved mode. A remote station refuses it (it has no audio). A station whose
translator lacks one of its translation languages (MADLAD has a fixed list) runs all the same:
it is written down, alerts on its own words and is translated into the rest, while
`App.untranslated` names what is missing (`App._check_translations()`, after every change of a
station, its translator, the model order or a download). The page gets that as the station's
`reason` and `translate_to_missing`, from startup on. `Pipeline.ingest` takes
a transcript made by another Wavescribe (remote stations) through the same store, rules and page,
translating only into languages it didn't arrive with. `status()` reports the loaded models,
load failures, models that failed 20 calls in a row, why a station is down and when it is tried again, models that couldn't be loaded (`models.retry`: why in plain words, `modelload.py`, and when each is tried again; a model that failed is tried after 1, 5, then every 15 minutes, never once per line or utterance, and at once when its files change, a setting changes, a station stops or a model is let go, or a gigabyte more memory is free; meanwhile what wanted it is told why at once, and a speech model that fails at the start leaves the run going), the language model stuck
inside a call (`models.stuck`: its id, name, `for_s` and the sentence, after `STUCK_S` without a
word), and per-station lag: seconds from the end of an utterance to its text and to its
translations, and from the segmenter's hand-over to its text (`wait_*`: queue and recognition,
what grows with load; an utterance of long speech is handed over only at a pause or its split
at 20 s, never before 5 s, so up to 15 s after its end at any load), median and 95th percentile over ten minutes (a stream's
own buffering behind the broadcast comes on top and can't be measured here). A model call that raises costs that one
utterance (counted under `dropped`), never the worker. A station whose capture raises (its source,
its VAD, or loading its VAD or gate) is restarted on its own after a delay that doubles from 1 s
to 60 s, while the other stations go on; until it hears audio again, `status()` shows it as not
connected, with the `error` and `retry_in_s`. onnxruntime, MLX and CTranslate2 release the GIL while they compute. The queues are priority
queues capped at 200 entries, so memory stays bounded and a slow stage never blocks the stream
readers.

**Overload.** Keyword rules run on the ASR thread as soon as a line is written down, so they are
never behind translation. The one LLM does one thing at a time, in this order (the priority
each sorts at; equals in the order they came):

| | Work | Waits at most |
|---|---|---|
| -1 | model loads and swaps | |
| 0 | an alert's translation | |
| 0.3 | the check of a keyword match (`verify`): an alert on its way | |
| 0.4 | word suggestions for a rule being written on the page | |
| 0.5 | a question (Ask) | |
| 1 and up | station lines to translate, by station priority | 90 s, then the least important station's translation pauses (see below); 5 minutes, then shown untranslated |
| after every line | a digest's call | 2 minutes for all its calls together, then 10 s a call; from then on it sorts at 0.8 |
| after a digest | a stored line translated afterwards, on request, one at a time | none: it waits as long as anything is ahead |
| last | an LLM rule's pass over a station's recent speech | 60 s; from then on it sorts at 0.7 |

So live translation goes before a digest, and a digest someone waits for before the rules'
passes, which read the same lines a little later. Neither is put off for ever: the queue
moves an entry up when its time is up (`LlmJob.urgent_at`, `_WorkQueue._age`), so a rule's
pass takes its turn between two calls of a digest, a minute late at most plus the call under
way, and with a translation backlog that never ends a digest's calls and the station lines
take turns. A pass carries its lines from the moment it is queued, and the next lines collect
for the next pass, so none are dropped because a digest ran. Only a digest's call is ever
stopped once begun (see Digests): for what sorts under 0.6, never for a rule's pass. When a
queue is full, more urgent work takes the place of the least urgent station
entry (on the ASR queue: the least important station's newest utterance; on the translation
queue: the least important station's newest line, which is stored untranslated) instead of being
turned away; jobs are never displaced, and a station entry that is no more urgent than everything
queued is the one dropped. A station line that has waited 5 minutes (`MT_STALE_S`) for
translation is skipped: stored and shown untranslated now rather than translated late, since a
late translation only pushes every other line later. Nothing translates it later by itself; the
person can ask for it afterwards (*Translated afterwards, on request*, below).

Before it comes to that, translation gives way one station at a time (`translate/pauses.py`,
decided from the run loop about once a second). Writing comes first: the ASR thread hands a line
to the translation queue without waiting (`put_nowait`), and the keyword rules read it before it
is queued. Once a line of any translated station has waited `PAUSE_AFTER_S` (90 s, counted from
when the translator could work: never during a translator's load), the translation of the least
important station with lines waiting is paused: the highest priority number, then the station
started last. Its waiting lines are taken out of the queue, and its lines from then on skip it;
both are finished with the text alone and the flag `untranslated:<target>:busy`, and nothing
translates them later by itself (as nothing does a skipped line: a late translation for one
station, made while it is still behind, only delays the others, and the feed, the webhooks and
the page take a line once, with its translations). The person can ask for them afterwards
(below). Another station is paused only if translation is still 90 s behind
`SETTLE_S` (30 s) later, so the lines queued before the first pause have time to clear. A paused
station resumes by itself once no line of a translated station has waited `RESUME_BELOW_S` (15
s) or more for `CAUGHT_UP_S` (30 s) in a row and it has been paused for its hold, `HOLD_S` (60 s)
the first time and twice as long each time it is paused again within `CALM_S` (10 minutes) of
resuming, up to `HOLD_MAX_S` (15 minutes); the most important paused station first, one per
`SETTLE_S`. The lines finished this way and those skipped as too late or for want of room carry
the same `busy` flag, so no line goes untranslated without saying why. Rules never read a
translation, so none fires late or is skipped because translation is paused; an alert's own
translation (priority 0) and the LLM's checks are not station lines and are never paused. The
pauses live in memory: after a restart every station is translated again, and the lines left
untranslated keep their flag in the store. `translation_paused` and `translation_resumed` log
lines say each change (the station, how far behind, the hold, the lines left untranslated), and
the minute's `health` line lists the paused stations.
The thresholds (`PAUSE_AFTER_S` 90 s, `RESUME_BELOW_S` 15 s, `CAUGHT_UP_S` and `SETTLE_S` 30 s,
`HOLD_S` 60 s doubling up to `HOLD_MAX_S` 15 minutes) are chosen, not measured: named
constants in `translate/pauses.py`, to be set from measurements on a smaller Mac.

**Translated afterwards, on request** (`translate/later.py`, `App.later`). A stretch of one
station's stored text that has no translation (paused, skipped, no translator yet, or the station
wasn't translated then) is translated when the person asks: `POST
/api/manage/stations/<id>/translate-later` with `since` and `until` (seconds since 1970; the last
24 hours by default) and `limit` (500 lines at most), local only like every `/api/manage/` route.
`Store.untranslated` finds the lines heard in that window with no translation into one of the
station's `translate_to` languages (its own language left out), the newest first, among at most
5,000. Left out: a line whose flag says the model declined it, wrote a remark, or a reply too long
or empty (`NOT_AGAIN`: asked again, it says the same; counted as `skipped`), and a line heard in
the last 6 minutes with no flag (`PENDING_S`: live translation may still have it queued). Each
line is one `LlmJob` ("later") at `LATER_PRIORITY`, behind every station line, alert, check,
question and digest call, and the next is queued only once it is done, so live work waits at
most for the one line under way. It is translated by the station's own translator when it chose
one, with the reply check every line gets. While any station's translation is paused the request
waits (`held`); a line that finds the queue full, or whose place a live line takes, is asked again
5 s later; a translator that can't be loaded ends the request (`failed`). Requests run one after
another, at most 4 unfinished; `DELETE /api/manage/translate-later/<id>` stops one after the line
under way; `GET /api/manage/translate-later` lists them with their progress, and those finished in
the last 10 minutes. Each is `{id, station, languages, since, until, state` (`queued`,
`translating`, `held`, `done`, `cancelled`, `failed`)`, total, done, failed, gone, found, skipped,
translated, created_at, ended_at, message}`: `total` the lines it will translate, `done` those
translated, `failed` those the model couldn't translate this time (they keep the flag saying
why), `gone` those pruned or translated meanwhile, `found` the untranslated lines in the window
(more than `total` past the limit), `translated` the ids of the lines translated, `message` the
state in a sentence. A refusal is a 400 with its `code`: `nothing_untranslated` (with `skipped`),
`no_languages`, `no_translator`, `too_many`, `bad_range` or `bad_limit`; an unknown station or
request is a 404. `Store.add_later_translations` keeps each translation unless the line has one
into that language already, and puts the flag `translated:<target>:later` in place of the
`untranslated:<target>:<why>` one, so `/api/history`, search and the feed's `recent` tell a line
translated afterwards from one translated as it was said. The live feed, the webhooks and the
page's live view carried the line when it was said; nothing sends it again. Requests live in
memory: a restart forgets them, and what was translated is in the store.

A crash of the ASR worker lets the
translation worker finish what is queued before it ends. Every drop is counted: in `dropped`
(totals since start: `asr`, `mt`, `rules`, `filter`), in `dropped_why` (the same since start by
stage and why, `{"mt": {"declined": 1}}`: `full` and `stale` are lost to load, the rest are not),
per station over the last ten minutes, and
in the log as one `drop` line per stage and reason at most once a minute (with the count and the
stations), never one per item. `status()` shows it:

- per station, `behind_s: {"text": s|null, "translation": s|null}`: how long its oldest speech
  has waited for text (from when it was cut) and its oldest line for translation (from when its
  text was ready), including the one being worked on; null when nothing waits;
- per station, `dropped: {"asr": n, "mt": n, "rules": n}`: utterances never written down, lines
  left untranslated and LLM rule checks that couldn't run, over the last ten minutes (any reason,
  a model that raised included, and a paused station's lines);
- per station, while its translation is paused, `translation_paused: {"since": epoch seconds,
  "lines": n, "message": sentence}`: since when, how many lines were left untranslated since,
  and "Translation paused: catching up. This Mac fell behind with translation, …";
- per watch (`sources/watch.py`), while it has been deaf for 3 s or more (at once for an
  overload on none of its channels), `warning` (a sentence) and
  `deaf: "overload"|"interference"`; and from the moment a transmitter close by overloads its
  receiver until 10 minutes after the overload ended, `overload: {"t": epoch seconds of its last
  moment, "freq_hz": the channel it was caught on, or, on none of the channels, where it was to
  the kHz (null where that isn't clear), "on_channel": true|false (null listening by hand, and
  for a watch overloaded with no one channel standing out though its strongest signal was on
  one, as two transmitters close by at once; `freq_hz` null too),
  "message": "A very strong signal nearby overloaded Receiver A. Move the radio further away, or
  lower the gain in Radio → My setup, under the receiver's Details."}`, for the page to show in
  the watch's column and under Radio's Caught (a kind of radio that keeps nothing lists no catch
  there). With
  `on_channel` false, nothing was caught, and `message` and `warning` say so before what to do:
  "It was at about 445.906 MHz, not on one of the channels of PMR446 walkie-talkies (446.00625
  to 446.19375 MHz), so nothing was caught." (`radio/watch.py`, `off_channels`; "It wasn't on
  one of the channels of …" without a frequency; "the channels watched" for a range);
- overall, `load: {"state": "ok"|"behind"|"overloaded", "reason": sentence|null}`. `overloaded`
  when an LLM rule check or an utterance was lost for lack of room in the last ten minutes, text
  is 2 minutes behind, an LLM rule check has waited 2 minutes, translation is 5 minutes behind,
  or lines were skipped as too late; `behind` when text is 30 s behind, translation 2 minutes
  behind, a running station's translation is paused ("Translation paused on Talk: this Mac fell
  behind and is catching up. Its words are still written down as they are said"), or lines went
  untranslated because the queue was full. The reason names the worst one, for example "Too
  many stations for this Mac: translation is 6 minutes behind".

Thresholds are constants at the top of `pipeline.py`, and those of the pauses at the top of
`translate/pauses.py`. Every process runs with `HF_HUB_OFFLINE=1`
except `wavescribe models fetch`; the page's network use is listed under "Network use" below.

**SDR sources.** A `[[device]]` in the stations file names a dongle by USB
serial, with its centre frequency, manual gain and sample rate (a multiple of 240 kHz that the
RTL2832U takes: 0.24, or 0.96 to 3.12 MS/s; 2.4 MS/s by default); a station that sets `device = "a"` is heard on it at whichever of its `fm_mhz` falls in
the band (±1.08 MHz at 2.4 MS/s), and then the SDR is used instead of the stream. `RtlSdrDevice`
runs `rtl_sdr -d <serial>` (GPL, so a subprocess) on a thread in the main process, restarts it with
backoff when it exits or stalls for 5 s (1 s, doubling to 30 s), and hands each 0.256 s block of
IQ to every station on the dongle. What listens on a dongle stays attached while it is gone from
USB, so a station, a watch and the hand tuner carry on by themselves when it comes back
(tests/test_dongle_recovery.py). `radio watch` makes its device with `command_line=True`: a dongle that gives nothing
when first started stops it and ends its stations, with what `rtl_sdr` said (`unopened`), and
`rtl_sdr`'s words go to the log only; the command reads `heard_at` and `reconnects` to say when
the dongle stopped sending, and before it opens anything it asks the USB registry what holds the
dongle (`radio/holders.py`), so a busy receiver is refused at once. Each `SdrChannelSource` demodulates its station in numpy/scipy (`dsp/wfm.py`): mix to
0 Hz → two Kaiser-window FIR stages down to 240 kHz (flat to ±90 kHz, 60 dB down from ±120 kHz, so
a neighbour can't fold in) → phase discriminator → 48 kHz → de-emphasis (`deemphasis_us`, 50 µs
by default, 75 µs in the Americas) → 7 kHz low-pass → 16 kHz. Every stage keeps its state, so the
output doesn't depend on block boundaries; the first block after a restart starts a fresh
demodulator and is marked as a discontinuity. A station whose demodulator or RDS decoder raises
is restarted by the pipeline like any failed source; the dongle and its other stations go on.
Health adds the station's power in dBFS and the
share of 8-bit samples at the ADC's limits (overload), logged as `sdr_level` every 30 s. Demodulation
costs about 6% of one core per station ([MEASUREMENTS.md](MEASUREMENTS.md)). The rtl tools read `-d` as a device index before a serial (C `strtol`,
base 0), so a serial like the factory `00000001` is replaced by the dongle's index from the USB
listing each time a dongle is opened (`device_arg()`).

**Web page (`wavescribe serve`).** The same pipeline plus a local page, with no
new dependencies: `http.server.ThreadingHTTPServer`, Server-Sent Events for live updates (source
text as soon as ASR finishes, the translation a few seconds later, a re-checked line's new
text under the same key, and a status snapshot every second), and a page with no CDNs or web fonts, so it works offline. The page is built from
`frontend/` (React + TypeScript + Vite) into `web/dist/`, which ships in the package; the server
serves `index.html`, the hashed files under `/assets/` (cached for a year, since their names
change with their content), the icon and the bundle's licence notices, and nothing else. Its
socket queues connections up to the system's limit (`request_queue_size`), so a burst of them
(two tabs at once, a reload while the event stream reconnects) is never reset. A screen in its
own file (Settings, Radio, My setup, the move and antenna dialogs) that fails to arrive is
fetched once more, then the page reloads once (`lib/retry.ts`; a CSS preload goes straight to the
reload), and only then shows its error, whose button reloads.
Stations can be started and stopped at runtime. **Hear it** streams the station's decoded 16 kHz
PCM over a plain `fetch`, and the page plays it with the Web Audio API, so you hear exactly what
is transcribed. Raw PCM (32 KB/s) avoids the browsers' media players and needs no encoder. It costs nothing when nobody listens and works unchanged for SDR sources.

**Hearing an address before keeping it** (`trials.py`, `App.trials`, `/api/manage/hear`).
*Hear it* plays an internet address that isn't a station. A `Trial` reads a `StreamSource` once
(`max_reconnects=0`: a station's ffmpeg command and options, paced the same) on a thread of its
own, and feeds each chunk to its own `TrialTap`, which `/audio/<id>.pcm` reads instead of a hub
tap (ids are `trial.` and 8 hex digits; no station's id has a dot). Nothing else gets the audio:
no pipeline, gate, VAD, ASR, rules or store, and the hub's taps, the stations list and the feed
never see it. At most `MAX_TRIALS` (2) run: a new one stops the oldest nobody listens to, else
the oldest (`replaced`), and an address already running is that trial. A watcher thread stops
one whose tap has had no listener for `GRACE_S` (5 s, counted from its start too; `unheard`).
The end of its stream stops it (`ended` after audio, `failed` before), as do `App.pause`
(`paused`) and `App.close`. One that never played asks the probe (`probe_stream`) why, so its
`error` is the sentence Check gives: ffmpeg and ffprobe word the same trouble differently
(ffprobe's "Connection refused" is ffmpeg's "Connection to tcp://… failed: Connection
refused"), and the probe's sentence is the one the page already shows. Stopping one closes its tap (a listener that comes later is told the
end at once), kills its ffmpeg and waits up to 3 s for its thread, which reaps it. The four
newest stopped trials are kept to say why. The hub's status carries them all as `trials`, which
`for_lan` drops, and another machine's `/audio/<id>.pcm` is 404, as the ear's is.

The reading view has three parts. **The station list** down the left lists every station like
the panel of a receiver: a lamp (filled green for speech, a ring when quiet, amber for trouble,
an empty socket when off), the name, the language, a status word when the lamp can't say it
(music while the gate drops songs, listening, no speech for N minutes, reconnecting, stream
down), and a row of ticks that follows the audio level. Each row has a menu (show alone,
settings, stop), and the one playing shows a speaker; stations that are off sit below with
Start, and *Edit list* chooses which stations this device shows. Hovering a
station previews its last lines; clicking it (or pressing its number) adds or removes its
column. **Transcripts** fill the
columns below: continuous text per station, as many side by side as the width allows.
Paragraphs break on a 3 s pause or after 45 s, with a small timestamp at the start of each that
replays the audio. A station's text stays grey in the original language until its translation
arrives, and a click shows the original under any paragraph. **Alerts** sit in a rail on the
right on wide screens (1600px and up) and float over the columns on narrower ones while the
reader has them open; a new alert raises a short notice when the rail is closed, and *Show in
the transcript* opens the alert's station at its line (paging back if it is older than what is
loaded) and marks it for a moment. Phones show a list of stations with the last two lines of
each (Start on those that are off), and open one transcript at a time. The design tokens are in `frontend/src/styles/tokens.css`. Each viewer picks a
display language, text size, theme, and which stations to show; these live in that browser
only. A station not translated into the viewer's language falls back to its first
translation, and the settings say so.

Each kind of radio has one name everywhere, from one table (radio/kinds.py `KIND_NAMES`): a
`label` for rows and cards, a `name` as it stands in a sentence (the confirmations' sentences and
the terms are made with these), its `words` and its `warning` (what may be forbidden where the
person lives, and what to check, shown beside each of its confirmations). The confirmations and
the first run's kinds read it, and the page reads it as `kind_names` (in `/api/state` and the
confirmations), naming no kind itself. What may be done with each kind now comes the same way, as
`kind_rules` (radio/offers.py): per act, open, open after a named confirmation, or ruled out by a
fact (digital radio: no decoder). Nothing a confirmation can give is a ban: private radio is
off, quiet and unkept by default like the kinds that ask first, and each of its confirmations
opens what it names (listening, keeping more, letting it leave). The frequency and time of each
find (marks, the radio's history, the heard list) are kept by its kind's days
(`bandplan.where_days`). For digital radio, which gives no words (`bandplan.words_days`: none),
those days are all its setting means, by default like broadcast stations'; a stations file or
page setting that names digital radio's days keeps them as written. A look around's groups are places to look, not kinds, and keep their own names.

`GET /api/state` gives each station with what the page shows of it: besides its name, languages,
mode and whether it runs (`available`, with `reason` when it can't), its radio, so the page
needn't work that out: `device` (its receiver's id; null for a stream or another machine's
station), `watch` (what a watch listens to: the band id, or `[lo_mhz, hi_mhz]` for a range; null
for any other station), `languages` (the languages a watch or a station in language `auto`
transcribes: a watch's own, or those `auto` is narrowed to, `[]` for any Whisper tells; null for
any other station),
`privacy` (its class, radio/bandplan.py), `out_of_reach` (why its receiver doesn't hear it
where that is tuned, the sentence `reason` gives unless the station is switched off; null when
it is heard) and `reach_center_mhz` (the centre that brings it back: the shared planner's
answer for it, `radio/service.py` `reach_centre`, which keeps the receiver's other stations
where a centre can and still answers where none can, leaving the hand tuner aside; null when it
isn't out of reach, is switched off, or no centre hears it). `GET /api/manage/stations` gives each station `out_of_reach` and `reach_center_mhz`
the same way, and so do the stations listed under each receiver in `GET /api/manage/radio`
and `GET /api/manage/receivers`. Starting the station moves its receiver there (unless the
hand tuner has it somewhere that also hears it), asking first when that leaves others out
(*Radio*, below).

It binds to 127.0.0.1 by default. `--lan` binds every interface and prints the LAN addresses for
phones and tablets; requests that don't come from the machine itself are read-only (they can read
and listen but not start or stop stations), and every POST needs an `X-Wavescribe` header, which
a cross-site form can't send. There is no authentication, so use it only on a LAN you trust.
Other machines get at most 64 connections at once. Every request has 30 s to arrive, however
slowly its bytes come (a body gets more by its size), and a read or write that stalls for 30 s
ends the connection, so a stuck or hostile device can't hold the server's threads.
A request that a proxy forwarded (`Forwarded`, `X-Forwarded-For`, `X-Real-IP`, `Via`), or any
request under `serve --behind-proxy`, counts as another machine's, for those limits too (a
proxy on this machine connects from its address). Such a request reads the page's data (what was
said, alerts, catches, audio, live events: every GET under `/api/` but `/api/manage/`, and
`/audio/`) only with a feed token with the `read` scope, or a ticket
made from one (`feed.page_grant`), unless `serve --public-read`; the LAN reads it without one.
Asking the local model (`POST /api/ask`) from another machine needs `serve --allow-remote-ask`:
it spends the one LLM everything else waits for. `serve` prints one line at start saying which
of these holds (`server.access_line`). Every response carries a
Content-Security-Policy (`default-src 'self'`, no framing), `X-Frame-Options: DENY`, `nosniff`
and `Referrer-Policy: no-referrer`.
**The page's port** (`web/ports.py`) is taken when some socket listens on it, on any address,
as the system's table of sockets says: `netstat` on macOS, else `lsof`, and `/proc/net/tcp` on
Linux, read once for every port tried. Nothing connects to it. A fixed `--port` something
listens on is refused before models load (exit code 4): on macOS a socket with SO_REUSEADDR
binds 127.0.0.1 beside a program on 0.0.0.0 and then takes its local connections. `--port auto`
takes the first port nothing listens on. Connections still closing (TIME_WAIT) after a run
stopped don't listen, and the page's socket binds with SO_REUSEADDR, so a restart takes the same
port at once. Once the page listens, the table is read again for a program that started
listening meanwhile. Where no table can be read, sockets with SO_REUSEADDR bound on the IPv4
and IPv6 wildcard and loopback addresses and on the bind host stand in for it.

**History, search and replay.** With the store on (the default), the page opens with the last
300 utterances per station from SQLite, so a restart loses nothing, and each transcript has a
**Load earlier** button that pages back by segment id (`GET /api/history?station=&before_id=`).
**Show in the transcript**, from an alert or a search hit, opens a window around one utterance
(`GET /api/history?station=&around_id=`, `Store.around`): that utterance if it is still kept,
about half the window before it and the rest after, oldest first; near either end of what is
kept, the other side fills the window, and an id that is gone (or another station's) still
places it where that was said. **Going to a moment** (`at=`, seconds since 1970,
`Store.near`) opens the same window about the line said then: the last one that started at or
before it (`Store.line_at`, one seek in `segments_station_time`), else the first after it.
`GET /api/history/days?station=&tz=` (`Store.days`) lists the days a station has text on, in
the reader's time zone by its IANA name (`zoneinfo`; this machine's without it), with each day's
first and last line: the station's first and last line give the days to ask about, and one
statement asks each of them for its first and last line through `json_each`, two seeks in
`segments_station_time` per day, never a scan of the station's lines (at most ten years, none
more than a day ahead of the clock). Every `/api/history` request takes `limit`, at most 300
(the default; 50 for `around_id` and `at`); `around_id` wins over `at`, and both over
`before_id`. Old text is trimmed from the page only while the reader follows the live end, with a hard cap of
3,000 utterances per station. The search box (`GET /api/search?q=`) finds words in the source text
and in every translation, ignoring case and accents, at the start of a word (`*word` anywhere
inside one, `"a phrase"` in order; below, *Search*), and highlights the matches. A paragraph's timestamp, and each search hit, plays the archived speech
(`GET /api/segments/<id>/audio.pcm`) through the same Web Audio player as **Hear it**. Live
payloads carry the stored segment id, so the live stream and history merge into one list on the
page. Each utterance, live or from `/api/history` and `/api/search`, also says where it was
heard: `freq_hz`, the channel a watch caught it on or a radio station's own frequency
(`segments.freq_hz`; null for a stream or another machine's station), and `label`, what the band
plan in effect calls that frequency, with the channel number where the band has a list
(`bandplan.channel_label`: "PMR446 walkie-talkies, channel 1", as a watch's catches name it; null
without a frequency or for one no plan lists), with that band's id (`band`) and the channel
number (`channel`) beside it, so a program shows its own names without reading the label's
words; catches and scan rows carry `channel` beside their `band` and `label` too. `--no-store` falls back to 300 utterances per station in memory, with no search or replay.

**Radio in Read.** A watch added as a station is a station: its row, its column, its history, each
line with the channel it was heard on. **Caught on the air** is one more feed beside them, for what
was caught and isn't added as a station: the words heard in catches (`Store.caught`, joined to
`catches` as `Store.catches` finds a catch's words) whose station isn't configured (a watch run
from a terminal, one deleted since, and, once they are wired, look-arounds and scans), of open radio
(`bandplan.OPEN_CLASSES`: broadcast, amateur, utility) and of private radio while its words are
kept, after its `keep_more` (`bandplan.caught_classes`). Digital radio has no words to catch. `/api/state` gives its newest lines as `caught`, in the shape
of `recent`, and `/api/history?station=caught.air` pages and opens it as a station's column
(`before_id`, `around_id`, `at`; `caught.air` can't be a station id). Live, a line from a source that
isn't a station here, with a frequency and one of those classes, comes on the usual `utterance` event
with `caught: true` (`WebHub.caught_line`), which the page reads into that feed. For another
machine all three go through `WebHub.exports()` as any read does, so a class whose `export` is off
never shows, and, as Exports keeps what no configured station heard, Caught on the air stays on
this machine.

**Ask.** Above the search box, a question in any language goes to
`POST /api/ask`, which streams Server-Sent Events back: `waiting` (`says`, while the built-in
model loads before the answer begins, `WebHub.model_loading`, looked at every `ASK_LOOK_S`),
`plan` (stations, time range, search words), `sources` (the numbered excerpts), `text` (the
answer as the model writes it), then `done` with timings, `model` and `ai_generated: true`, or
`error` (with its `code`; a cause
joins after a full stop, `ask.unanswered`, and anything unexpected is `ask.FAILED` here as
elsewhere, what went wrong in the log only). A question refused for now is `busy` with the
`limit` it met (`questions`, `model`). Another machine may ask only when `serve` runs with
`--allow-remote-ask` (above); without it the answer is 403. Steps (`ask.py`):

1. **Plan.** The translation LLM (Qwen3.5-9B) turns the question into one line of JSON:
   stations, from/to, 3–8 search words, and whether it is an overview with no topic. The prompt
   lists each station with its language and when it was last heard, plus ready-made reference
   times ("30 min ago …", "yesterday …"), because the model gets clock arithmetic wrong without
   them. Search words are asked for in the translation languages, since every translated
   utterance is stored in them too, plus the languages of any stations named. A reply cut off
   mid-way is parsed field by field; one that lists (nearly) every station means all of them.
2. **Search.** BM25 over transcripts and translations (`Store.find`) in that range, at most 30
   excerpts; an overview takes 40 evenly spread ones instead (`Store.window`). If nothing turns
   up: the same words over the last 24 h, then a sample of everything said in the range, so the
   answer can say "nothing about X; meanwhile they talked about Y". The page shows which of these
   happened.
3. **Answer.** Excerpts go in as their translation only (half the prompt, so twice as fast; each
   citation on the page shows the original and plays its audio), at most 12,000 characters. The
   model answers in the question's language and cites `[n]`; follow-ups carry the previous two
   turns.

The job waits behind alert translations and the checks of keyword matches, and runs ahead of
the continuous backlog, which pauses for the few seconds an answer takes; a digest's call
under way stops for it, and an LLM rule's pass waits for it. The plan and the answer are one
job that no other work stops once it has begun, so a question is never crowded out by work
that keeps coming. Only its own asker stops it: the page's connection closing, or its 180 s
(`ASK_TIMEOUT_S`) running out, sets the `stop` the route gave `Asker.ask`, which is asked before
the model starts and at each piece of text it writes (`on_text` raises `Stopped`, as a digest
gives way); the job then ends with `error` `stopped`, logs `ask_stopped` and frees its place, and
the route's own `timeout` sentence says whether the answer was stopped or never began
(`ask_time_up`). A call stuck inside the model can't be interrupted: the pipeline reports it as
`models.stuck` after `STUCK_S` (5 min) without a token (`LlmTranslator.alive_at`) or a finished
job, on monotonic time that stops while the Mac sleeps, and Ask refuses at once (`no_model`)
while the assistant's jobs run on that model. Alerts never wait for it: they don't use
translation.

**Digests.** `POST /api/digest` (`wavescribe digest`, the agent tools `digest` and `now`) takes
stations, a time and a language, and answers once the digest is written; it isn't stored. The
time is `minutes` or `since`, and `until` (seconds since 1970, by default now) for a window that
ended earlier: never in the future, and the window no longer than for `minutes` (a day, six
hours for another machine); `now` takes none. Steps (`digest/__init__.py`):

1. **Select.** What was said in the window, as its translation into the reader's language where
   there is one, without songs (flagged as another language), utterances of under three words
   (idents, greetings) and repeats. The stations share about 36,000 characters fairly, at most
   a prompt each (a quiet station leaves what it doesn't need to the others), sampled evenly
   over the window when one said more. Without stations named, those heard in the window,
   watches left out. Another machine's request sees only what may leave this one.
2. **Write.** The excerpts go to the translation LLM in prompts of about 12,000 characters
   (about 10 s each on a recent Mac), each station whole in one of them, and each prompt in
   parts of the window of about 4,000 characters, as many as it fills, rounded: asked for five
   points from fifty excerpts, oldest first, a small model writes about the first stories it
   reads, and reading a prompt in three calls costs about what one does. A part asks for a
   few one-line points (notes) in the reader's language, the most important first, each
   citing the excerpts it rests on as `[n]`; the stations a point names come from those
   excerpts, never from the model's words. It is told to leave out advertising and sponsorship
   and the station's promotion of itself (programmes and when they are on, trailers, jingles,
   contests), which fill much of a station's airtime and read like news to a small model, and
   to answer `NONE` when that is all there was; the choice below is told so too. The model
   can still write ad notes for a part that holds an ad break, which the choice then leaves
   out. Nothing checks it: no cheap test tells an advert from news. A range (`[1-23]`) is read whole. A point that cites none of them is
   dropped and counted, and so is one that shares no word with any of those it cites (`sourced`:
   folded words of four letters or more, compared by their first six, numbers, and pairs of
   characters in scripts written without spaces; checked only when one of the lines has text in
   the reader's language). Sharing a word lets through what a small model most often gets
   wrong: a name from another story or from what it knows, a figure no one said. So every name
   and number a point states (`stated`) must also be in one of the excerpts it keeps, in any
   of its texts or in the station's name and time it was shown with. A name is a word with a
   capital within a sentence or after its first letter (EU), compared as words are; numbers
   are digits, compared by value, "2,300" being 2300 or 2.3 and "2,9" 2.9. Names are checked
   only when one of the lines is in the reader's language (place names change with the
   language), numbers always. Whether a capital makes a name is told from the text, as no code
   knows languages: when over a fifth of the words within the sentences given start with a
   capital (German writes its nouns so), only acronyms count; a point written mostly in
   capitals states no name. Known limits: a detail taken from another story told in the same
   excerpt, a relation turned round, a number in words, and a name whose stem changes when it
   is inflected, which leaves a good point out. A point keeps three of its excerpts at most:
   first those that say what it states, as few as say it all, then those that share a word
   with it, spread over all it cited; two points citing the same excerpts are one. A prompt
   rule asks for one story per point, its details from the excerpts about it. A point
   is cut at a sentence's end to 300 characters, and a reply of `NONE` is never shown: only when
   every part said so does the digest say, in Wavescribe's words, that nothing stood out in
   the lines read. A window that fills one part is the digest, in one call (so is `now`,
   which is about the last excerpts); otherwise a short last call picks the five points that
   matter most, by number, from the notes shown one from each part in turn, the latest part
   first, each with the time of what it rests on, since a small model favours what it reads
   first; of two that matter as much, it is asked for the later. When it picks fewer than
   five, the digest has fewer points: the notes it left out, it left out on purpose, so
   nothing makes the number up. Only a reply
   that names no note is replaced, by the notes in the order shown. A part keeps six notes at
   most, twice those asked for, spread over the model's list from its first to its last: that
   bounds the choice's prompt when a model lists every excerpt, and filters nothing. When a
   model lists more points than asked in a digest of one call, each station's share is spread
   over its list, first and last, never its first few. When the model read a sample, the
   notice says it was spread evenly. Each call logs a line, `digest_call`, with the request's
   id, its `stage` ("part 2 of 3", "choice"), the points the model gave (`given`) and those
   kept (`kept`), those dropped by why (`uncited`: citing nothing given; `no_word`, `no_name`,
   `no_number`: nothing cited says it; `same_sources`: the sources of a point before it;
   `over`: beyond the bound), the span of time the kept ones cite (`cited_since`,
   `cited_until`) and the `seconds` it took; never a word of what was said. It is how a digest
   whose points all come from one end of its window is traced to the model or to the checks.
3. **Queue.** Each call is a job of its own, queued once the one before is done, behind
   every station's translation and ahead of the LLM rules' passes (the order is under
   Overload), so live translation runs between the calls. A digest of busy stations is ten
   calls at most (nine parts and the choice), each a prompt of about 1,000 tokens and a reply
   of up to 500; how long that takes depends on the Mac and on how much is being translated
   meanwhile.
   Live translation doesn't hold a digest up for ever: its calls wait 2 minutes behind the
   station lines in all (`PUT_OFF_S`, less the time it stood in line), and from then on each
   call waits 10 s at most (`BETWEEN_S`) and goes ahead of them, so with a backlog that never
   ends the two take turns. While a call generates, it checks between tokens whether a job
   that sorts under 0.6 waits (an alert's translation, the check of a keyword match, a
   question, a model load) and stops, to start again from scratch behind it; a call that has
   stopped three times isn't started a fourth, and the digest is refused. It never stops for
   an LLM rule's pass: one is queued for each station every 45 s, about as often as a call
   ends, and stopping for them, a digest of three stations with one LLM rule on would never
   be made. A pass waits for the call under way and goes before the next. Reading a prompt
   can't be stopped, so an alert's translation can still wait that long: about 10 s for a full
   prompt on a recent Mac. When the queue is full, a digest's call that still waits behind
   the station lines takes nobody's place, is the first thing other work takes the place of,
   and is queued again by whoever waits for the digest (every 0.25 s) until there is room;
   one that has waited its time takes the place of the least urgent station line, as a rule
   check does. A digest waiting, however long, is neither a station behind nor dropped work
   in the status.
4. **Line.** Two digests are made at once; four more wait in line in the order they came,
   each taking its turn before it reads the store, and a seventh is refused at once (503,
   with about when a place comes free). A digest is refused as not made in time 10 minutes
   after it was asked for (`TIMEOUT_S`), wherever it stands. Scheduled digests stand in the
   same line and wait the same way.

While a digest isn't made yet, the `status` this machine's page gets (in `/api/state` and in
each `status` event) lists it under `digests` (`Digester.status`), in the order asked:
`{"id", "kind", "here", "state", "waited_s", "behind", "behind_what", "turn_in_s", "call",
"calls", "gives_up_in_s"}`. `state` is `in_line` (`behind` digests must be made before its
turn), `waiting` (its call is queued: `behind` units of the model's work sort before it as
things are, of the kinds in `behind_what`, most frequent first: `translation`, `alert`,
`check`, `rules`, `question`, `digest`, `model`, `other`; `turn_in_s` is how long at most
until it goes ahead of the station lines) or `writing` (the model is on its call); `call` of
`calls` is the one it waits for or is on, null until it has read the store. Another machine
sees only the digests other machines asked for, without their ids.

A refusal for lack of the model's time is 503 with `code: "busy"`, `retry_after_s` (also the
`Retry-After` header) and, when the digest waited, `waited_s` and `busy_with`: what the model
spent that wait on, from the last 2,000 units of its work (`Pipeline.llm_spent`), as
`[{"kind", "names", "seconds"}]`, the most first, at most three kinds, each a tenth of the
time or more; `names` are the stations translated or the alert rules read for, and empty for
another machine. The sentence says the same: "live translation of A and B and the alert rule
'x' kept the model busy for 10 minutes, so no digest was made in time; try again in a
minute", or, for a call that stopped too often, "checks of what the alert rule 'x' matched
kept the model busy; try again in a minute". The time is a true one: for 15 minutes after
such a refusal (`OWED_S`), or until a digest is made, the next digest is owed its turn. Its
calls wait 10 s at most behind the station lines from the first, and stop only for an alert's
translation, a model load or the stop (what sorts under 0.3); a check or a question then
waits for the call under way, as a rule's pass does. The log has `digest_crowded` with the
seconds per kind, and each `digest_call` says how long the call `waited` for the model and
how often it `gave_way`.

In simulated time (`tests/test_llm_turns.py`: a fake model that reads 380 tokens a second and
writes 40, three stations saying a line every 8 s, a digest of the last 20 minutes in ten
calls), the digest takes 126 s with no LLM rule and 139 s with one, whose passes are then
read up to 68 s after they were queued; with translation falling ever further behind (4 s a
line) it takes 306 s, of which the first 124 s waiting.

**Cancelling and reading again.** Each request has an `id`, the asker's (8 to 64 letters,
digits, `-` and `_`: the page sends a random UUID) or one made for it, which the answer
carries; a second request with the id of one being made is refused (`id_in_use`). The request
blocks until the answer, so the page cancels by the id it chose: `POST
/api/digest/<id>/cancel`, past the same gate as asking, sets the digest's cancel event. That is
the event the give-way path already checks, so no second path stops the model: a call still
queued is skipped when its turn comes, without touching the model; a call being written
raises at the next token, as when it gives way, and isn't queued again, so the model goes back
to live translation at once (a prompt being read still can't be stopped). The waiting request
answers 409 `cancelled`. Another machine cancels only what other machines asked for. The last
eight digests are kept in memory by id (`Digester.kept`), so that the page can have one read
aloud again (`POST /api/digest/speak`) without spending the model; `POST
/api/digest/speech/stop` stops the one being read (`Speech.stop`). Both are controls.

**Past summaries.** Every digest made, asked for (the page, `wavescribe digest`, the agent
tools, another machine) or on a schedule, is also kept in the store's `digests` table
(`Digester.keep` after `run`; a digest that can't be stored is still answered).
`GET /api/digest/past?limit=&before_id=` lists them newest first, 20 a page by default, without
the answer's points, sources and alerts; `GET /api/digest/past/<id>` gives one in the answer's
shape. Another machine gets only those whose stations and classes may leave this one, left out
before the limit so that a page is never short while more follow, and their alerts as
`Exports.alert` gives alerts. They go with the text they were made from and the newest 200 are
kept (*Data model*).

The answer says what became of the digest (`outcome`: `points`, `nothing_said`, `not_read` with
the stations and why in `unread`, `nothing_stood_out` or `unsourced`; with nothing kept from a
station whose songs the gate dropped in the window, `nothing_said` says it played music, from
`Pipeline.music_heard`) and who wrote it from how
much (`notice`: the local model, lines read of those said, the window, and the stretches of
it in which nothing was heard). Those are judged from the store (`Digester.gaps`, `unheard`),
not from when this run started, since a run started a minute ago reads what an earlier one
wrote down. The store keeps no record of when a station was listened to, only the lines
(`Store.heard`), and a stretch without lines is a station playing music as often as Wavescribe
not running. So the lines of every station the asker may see count, whichever
the digest is about, and only a stretch with none from any of them can be one nobody listened
in. It is one when it lasts longer than the shortest limit of the stations heard until it
began; a station's limit (`quiet_limits`) is half as long again as its longest pause of the
last day that another station's lines, one every five minutes at least, show Wavescribe
listened through, ten minutes at least and an hour at most, and thirty minutes for a station
with fewer than twenty such pauses (a new one, or the only one, whose pauses show nothing). A
stretch that no line came before in the hour before the window always is one. This run's
start is used one way only: it has listened since, so a stretch ends there at the latest.
Each is cut to the window and named when it takes over ten minutes of it ("Nothing was heard
between 16:50 and 17:05", "before", "after"; more than three are counted). Known limits: a
restart shorter than the limit isn't named; with one station, an earlier run's hour of music
is; and a stretch of this run in which a station dropped or the machine slept isn't, as
nothing in the store tells it from silence. The alerts
announced in the window come with it in the words they were announced in: each incident once,
at the time it was announced (first, or when it got more serious; the first mention of one
whose delivery reached nobody, which the store keeps no time for), about what was said, medium
and above; never one only logged, whose severity's actions tell nobody.

A digest spends the model as a question does, so it passes the same gate (`do_POST`): from
another machine only with `serve --allow-remote-ask`, and through a proxy with a read token
unless `--public-read`. For another machine, a digest covers six hours at most, reads and
counts only words that may leave, and names no station that may not. Reading it aloud is a
control: this machine only, never through a proxy.

Read aloud, a digest takes the alerts' voice for its language and never sounds like an alert:
it opens with a fixed sentence (`summary` in `[speak.<lang>]`, built in for English) saying it
is a Wavescribe summary, of which stations and hours, written by the local model from how many
lines; names the earlier alerts about what was said only by time and rule (`earlier`); then
reads its points. A digest without points is shown, never read. Each sentence is a `say` of
its own, which an alert, the page's Stop or the app closing stops at once; a reminder, never
spoken, leaves it. A digest that comes while an alert is being spoken waits for the voice, a
minute at most (`ALERT_WAIT_S`); then it isn't read, and the log says so.

Scheduled digests run at the first real minute whose local time is on a period, so a change of
the clocks neither skips nor repeats one, at least a minute apart; each covers the time since
the one before, and each is shown as a notification without the alerts' sound, whatever became
of it. The page sets the schedule too (`/api/manage/digest/schedule`, local only like every
control): checked as `[digest]` is, with a coded refusal naming the field, saved as
`[alerts.digest]` in `config/ui.toml`, which takes the place of alerts.toml's whole table
(`off = true`: none), and applied at once: the running `Scheduler` is stopped (its own closed
event; a digest it is making is dropped) and a new one started. A page schedule that no longer
loads at start (a station it names was deleted) is logged and skipped; a broken file table
still stops the start, except for one with no language while neither `notify_language` nor the
home's languages give one (`no_language`): it waits, the page's view says `needs_language`,
and it starts once a language is chosen (`App._digests_waiting`). Read aloud in a language
whose voice has no `summary` and `earlier`, a digest is its points alone.

### The page's places and Settings; feed and receivers

**Settings from the page.** Whatever the page changes goes to `config/ui.toml` (`settings.py`),
written by the program (mode 0600, replaced atomically) and laid over the hand-edited
`stations.toml` and `alerts.toml`, which are never rewritten. Sections: `[[station]]` and
`[[device]]` added on the page; `[overrides.<id>]` and `[device_overrides.<id>]` for file
stations and dongles; `[run] stations`, the stations to start next time; `[models]`, the chain
order per capability; `[retention]`; `[node]` (name, public URL); `[[output]]`; `[[feed_token]]`
(SHA-256 hashes only); `[alerts]` (delivery, actions, voices, rules added on the page, rules
switched off, and `[alerts.digest]`, the digest schedule in place of the file's); `[radio]`
(the band plan's region, `[radio.policy.<class>]`, what is kept of each kind of radio, and
`[radio.receiver.<id>] antenna`, the antenna that feeds it); `[[antenna]]`;
`[remote_privacy]` (the class another machine gave each remote station). A `config/ui.toml`
that can't be read is set aside by serve as a dated copy (`ui.damaged-<stamp>.toml`) and the
settings start afresh, which asks again for the terms and every confirmation; any other reader
refuses with a sentence (`damaged.py`). A broken override is reported and skipped, never fatal: the station keeps its
file settings. An override that leaves the station as the file has it (a language added and
removed again, a form that sends unchanged fields) is not saved, and the page's "changed here"
(`overridden`) lists only the keys that make the station differ from the file; a kind kept
stricter after a change of region (`privacy_floor`) is always kept. A page's `acknowledge` is
never kept on a station: it confirms listening for the kind (`radio/confirmations.py`). `App` (`app.py`) owns the running parts and applies each change live, without a
restart: stations are added, changed, started or stopped in the pipeline; rules and outputs are
swapped in place; retention applies at once: a change to retention or to a class of radio
(Settings → Storage and privacy) prunes straight away, and the store prunes at start and every ten minutes in the background (it
checks every minute).

**Read, Radio, Internet and Settings.** The header has three places, Read, Radio and Internet
(`shell/places.tsx`; on a phone, a bar at the foot), the lamp, whose menu has Pause listening and
Health, and the gear for Settings. Radio (`#/radio`, `#/radio/look`, `#/radio/caught`, `#/radio/events`,
`#/radio/at/<mhz>[/<kind>][/<time>]`, `#/radio/setup`), Internet (`#/internet`, `#/internet/link`) and
Settings (`#/settings/<page>`) are separate chunks of the built page that load only when opened
(still no CDNs). An address of the earlier layout (`#/listen`, `#/add/<page>`,
`#/manage/<tab>`, `#/settings/stations`, other `#/radio/<page>`) is replaced by the page that
took its place (`lib/router.ts`, `movedHash`). Each control has one home; where a second entry
point helps, it is a link to that home. **Add a station** asks "From the internet or from the
radio?" and opens that place. While the machine has no station, Read opens on its first screen
(`reading/FirstScreen.tsx`, `firstChoices.ts`): *What do you want to hear?*, with a door to
Internet and one to Radio, which says whether a receiver is set up. While none is set up, Read's
first screen looks once for plugged-in receivers (`pluggedIn`: one `GET /radio`, whose USB
listing opens no receiver), so the door says how many are plugged in and not in use, as Radio
does, and leads to Radio, where one is put to work. It looks only while no receiver is set up, so
the listing never runs beside a working one; once per opening of the page, never on a timer; and
it never holds the screen back: the line changes when the answer comes, and until then, or if
the route fails or the device can't reach it, the door says what it says with none.

**Read** is the live columns, Earlier (`#/earlier`: what was said before, by day and time),
search, Ask and Summary. **Hear it** at the head of a column plays the station (a stopped one
starts first, sound only), and the column's ⋯ opens the station's card
(`shell/StationCard.tsx`): Hear it, Start, what is kept of it, its languages, what to ask of it,
Details with every technical field, **Edit** (the station editor, below) and Stop.

**Internet** (`shell/InternetPage.tsx`) searches the station directory, plays a station through
Wavescribe before anything is kept (*Hear it*, below) and adds it with **Add as a station**. **Paste a
link** takes a stream's address or a playlist and tells them apart by itself; *Other ways* there
follows another Wavescribe.

**Radio** (`radio/`) shows the receivers on a map of the radio where you are, one lane per receiver,
and **Selected** beside it, with Hear it and Add as a station; **Go to** a frequency; **Look
around** with every free receiver; **Caught**; **Hear whoever talks** and **Watch this band** in a
band's view; and **My setup** (`radio/setup/`): a receiver plugged in to add, each receiver's tuner
and antenna, and under its Details its stations, centre and gain, width (sample rate) and frequency
correction (ppm) under *Advanced*, a live spectrum to test the antenna and its own signals; then the
region whose band plan names each frequency. In a narrow window Radio is a list (below, *Radio*;
RADIO.md has the page).

**A station's card** is where a station is changed:

- **The station editor:** sound only, transcribe, or transcribe and translate; edit languages,
  order and the speech and translation models; switch off or delete. An edit
  (`POST /api/manage/stations/<id>`) may change `languages`, the ones a station in language
  `auto` may be; a station in one language refuses them (send `languages: []` with a change
  away from `auto` that had some). `GET /api/manage/stations` and `GET /api/manage/radio` both
  give `defaults: {language, translate_to, translate_state}`, which the one Add as a station dialog
  fills a new station from: the stations file's language (null when it gives none) and the home's
  languages (`App.home_language_view`, `settings.home_languages`): `[home]` in ui.toml
  (`translate_to`, or `translate = false` for the stations' own words, since ui.toml leaves
  empty lists out), else the file's `[defaults] translate_to`; `translate_state` is `unset`,
  `none` or `set`. `GET/POST /api/manage/home-language` reads and chooses them (`{state,
  translate_to, source, following}`, `following` the names of the stations a change takes
  along; `[]` is none; 400 `bad_language`). A station given languages while no translation
  model is downloaded says so (`reason`, `translate_to_missing`), as one without its speech
  model does, and each line says why it has none (`no_model`); so does a run started that way
  (`plan_available` stops only for a translator named with `--translator`). A station whose own entry names
  no `translate_to` (`StationsConfig.follows_home`, or a page station without the key: the one
  Add as a station dialog, `shell/KeepDialog.tsx`, sends the key only when the person chose) is translated into
  them as they change, None included, once there is a choice: the page's takes the place of
  `[defaults]`.
  Each station in `GET /api/manage/stations` says so (`follows_home`); an add without
  `translate_to` follows, and `POST /api/manage/stations/<id>` with `translate_to: null` makes
  a station follow again (a page station drops the key, a file station its override).
  Its `alert_languages` follow too when neither it nor `[defaults]` names any; one that names
  its own `translate_to`, `[]` included, never changes. An empty `notify_language` on the page
  is its choice of the original words over the file's, read as none. The home's first language is what LLM rule reasons and digests asked
  without a language are written in (none: the line's own language, and a digest refused with
  `no_language`); `POST /api/manage/rules/try` needs `language`.

**Settings** has Alerts (where it opens), Languages, Display, Storage and privacy, Connections
and Health:

- **Languages:** the home's languages (above), then each model by its name (`name` in
  models.toml), led by what it does
  and its size (`summary`), whether it fits this Mac in words, installed and in use, and a
  licence that needs accepting; under its Details the measurements, memory and speed estimates,
  licence and tier, credits, source and id; download, accept a licence, reorder the chains;
  search Hugging Face; the translation languages. *Recommended for your stations* is what the
  choices need, no more (`admin.models_view`): `recommended` has a speech chain per language a
  station here is written down in (none for one only listened to) and `translation` only when
  the home's state is `set` or a station here translates into a language not its own
  (`admin.translation_wanted`); otherwise the translators are in `optional.translation`, which
  the page offers on a line of its own, and `llm` names the model that writes summaries,
  answers questions and reads LLM rules (`admin.writer_model`: the first `mlx-lm` translator
  installed, else the first that fits; null when none fits).
  **A plan before any station** (`GET /api/manage/models/plan`, `admin.models_plan`), for a
  first start that asks what the person wants. It reads the registry and the disk only: no
  network, no download, no model loaded. Its parameters:
  - `want`: `read` (written down), `translate` (also translated) or `assist` (also summaries
    and answers).
  - `languages`: the languages spoken, BCP-47, comma-separated; `auto` means detected.
  - `into`: the languages to translate into, needed from `translate` on.

  A missing or bad parameter is a 400 with `error`. The answer:
  - `jobs.speech`: one job per language, `{language, recommended, options, cannot, stronger,
    no_stronger}`.
  - `jobs.translation`: the same without `language`, null for `read`. A translator must know
    each language spoken and each of `into`.
  - `jobs.assistant`: null unless `assist`; the same, with `same_as: "translation"` when the
    translator also writes (an `mlx-lm` model), so the page never counts it twice.
  - `always`: the speech detector and the music filter, as *Download what's missing* counts
    them (an installed one, else the first in its chain).
  - `download`: each job's recommended model and the `always` models, those not installed,
    each once. `download_gb` adds up their sizes; `unknown_sizes` names those the registry
    gives no size for, left out of the sum.
  - `memory_gb`: what the recommended models need together, never more than
    `machine.budget_gb`. `memory_measured` lists the measurements it counts, each `{models,
    peak_gb, steady_gb, measured}`.
  - `disk_free_gb`: the free space where those models go (the Hugging Face cache, or
    `models/` for a model from a URL; with nothing to download, both), the least of them.
  - `machine`, as `GET /api/manage/models` gives it.

  How a job chooses (`admin.models_plan`):
  - *Its models:* every model that does the job, in this order: the chain's measured models
    (an entry with a `tested` line), its others, then the registry's other models of the kind,
    measured first. Language `auto` takes models that tell languages apart.
  - *Together:* the recommended models fit `budget_gb` together; a model two jobs share counts
    once. Models measured loaded together in one process (`[[measured_memory]]` in
    models.toml, `MeasuredSet`: the footprint at the peak, from docs/MEASUREMENTS.md) count by
    that peak, the others by their estimate (`need_gb`); a sentence with the memory says
    "measured at the peak" where every model in it was measured with the others, else "about"
    ("together they need 10.1 GB, measured at the peak, of the 10.0 GB Wavescribe may use").
    The translator is placed first, in its order, then the model that writes, then each
    language the first model that fits beside them, a downloaded one first. When that leaves a
    language out, one speech model for every language, where one fits. When no translator
    leaves room for all of speech, speech is placed first and the translation says why.
  - *Stronger:* a model whose registry entry names the recommended one in `stronger_than` is
    `stronger` when it fits beside the others with room (a good fit), never recommended on
    that alone; else `no_stronger` says why ("… could do this better, but this Mac hasn't the
    room for it beside the other models: together they need about 11.3 GB of the 10.0 GB
    Wavescribe may use.", or
    "Nothing listed does this better than Qwen3.5 9B.").
  - *No model:* `recommended` is null and `cannot` says why in plain words with the numbers of
    its fit: "No speech model here knows Kalaallisut.", "This Mac has 8 GB; the model that
    writes summaries and answers needs about 7.4 GB of the 2.0 GB Wavescribe may use.", or "No
    room beside …: with the translation model they need about 3.1 GB of the 2.0 GB Wavescribe
    may use on this Mac."

  Each option has:
  - `id`, `name`, `summary`, `tier`, `license`, `accepted`, `installed`, `fit`.
  - `role`: `recommended`, `stronger`, `alternative` or `doesnt_fit` (too big for this Mac
    alone). Options come in that order, each role in the job's order.
  - `fits` (this Mac alone) and `fits_beside` (beside the other jobs' recommended models and,
    for a Whisper offered beside a speech model that isn't one with the second listen on, that
    model too: it would stay loaded to listen again to its lines, and `why` says so with the
    way out).
  - `size_gb`, `download_gb` (0 when installed) and `memory_gb` (its estimate loaded; null
    with no size known); `memory_measured`, when a measurement of it loaded with the others
    counts: "Measured by us loaded with Qwen3.5 9B: 7.9 GB together at the peak, 6.6 GB
    steady."
  - `measured`, `tested`, and `evidence`: "Tested by us: …" from the `tested` line, else "Not
    tested by us; its makers list 34 languages." (or "say it takes any language").
  - `why`, for a newcomer: why it is recommended; for a stronger one, the entry's
    `stronger_why`; for the rest, its size against the recommended one and its summary.
  - `doesnt_fit`: null, or "Doesn't fit this Mac: it needs about 7.4 GB, and Wavescribe may
    use 2.0 GB of its 8 GB.", or "Fits this Mac, but not beside …: together they need about
    11.5 GB of the 10.0 GB Wavescribe may use."
  - `unsafe`: for a translator with `unsafe_targets`, "Unsafe: in our tests it invented facts
    in translation.", whatever the languages; else null.
- **The first run** (`setup.py`, under `/api/manage/setup`; `wavescribe setup`,
  `agent/setup_cli.py`). It reads this Mac and `config/ui.toml` (`[setup]`) only: nothing is
  sent, and no country or language is chosen for the person; a guess from this Mac's settings is
  a labelled `suggestion`, never applied.
  - `GET /setup`: `steps` (`id`, `shown`, `state` `done`/`skipped`/null, `skippable`) in the
    order of the table `setup.STEPS` (id and the goals that show it: a line each), `next`,
    `goals` (each with `chosen`), `country`, `on_air`, `declined`, `first_screen` (`radio`, `read`,
    `alerts` or null), `finished`, `in_use` (a station or a model here already) and `terms`.
    `POST /setup/steps/<id>` `{state}`, `POST /setup/skip` (every step left skipped, nothing
    else changed), `POST /setup/restart` (states cleared, choices kept), `POST /setup/goals`
    `{goals}`. Goals (`setup.GOALS`): `internet_stations`, `fm_radio`, `amateurs`, `air_sea`,
    `translate`, `alerts`, `summaries`; none for private or digital radio, and `air_sea`
    confirms nothing.
  - `GET /setup/where?lang=`: `country`, `suggestions` (`[{country, name, from}]`, from
    `bandplan.assumed_countries`: this Mac's time zone's country from `zone.tab` first, as it
    says where the Mac is, then its region setting's, which says how dates and money are written
    and stays after a move; one when they agree, none once a country is chosen; a zone `zone.tab`
    doesn't list gives none), `suggestion` (the first, for older readers), `countries` (CLDR
    names), `region`, `region_name`, `region_source` (`page`, `config`, else where the assumed
    country came from: `zone`, `locale` or `none`), `bands`, and `notes` (`have: false`: no notes of our own
    for any country). `POST /setup/where` `{country}` stores it and sets `[radio] region` by
    `bandplan.region_for_country`, through `RadioService.set_region`, which never makes a
    station less strict; null clears the country and leaves the region.
  - `GET /setup/languages`: `on_air` (`state` `unset`, `detect` or `set`, `languages`, and the
    words for `detect`), `stations_speak`, `suggestion` (this Mac's `AppleLanguages`, "on this
    Mac", never chosen) and `home` (`/home-language`). `POST /setup/languages` `{on_air}`: tags,
    `"detect"` ("I don't know yet": the plan takes the speech model that tells languages apart),
    or null.
  - `POST /setup/jobs/<job>` `{declined}`: `translation`, `rules_in_words` or `summaries`
    switched off knowingly (`[setup] declined`); the speech models can't be.
  - `GET /setup/receivers`: per receiver, in `colour_order` (the order the page colours them):
    `serial`, `plugged_in`, `free`, `busy`, `busy_code`, `trouble`, `set_aside`, `antenna`
    (`{id, name, kind, place}`), `role`, `role_default`, `stations`; and `found`, the dongles
    plugged in but not set up. Roles (`radio/roles.py`): `look`, `stations` or `both`, in
    `[radio.receiver.<id>] role`, which `radio/plan.py`'s `role()` reads too; unset, with
    several receivers one a station names (`device`) is `stations` and the rest `both`; a lone
    receiver is `both`.
    `POST /receivers/<id>/role` `{role}` (null: the default) stops nothing. A look around takes
    free `look`/`both` receivers while one is free or held by it (`RadioService.free_for_look`,
    `prefer`), else every free one, and says so in the look's `fallback`.
  - `GET /setup/kinds`: per class, in the order broadcast, amateur, utility, digital, private:
    `name`, `words`, `rule` (`open`, `asks_first`, `cant_be_read`), `bands`, `groups`, `kept`
    (the policy in effect), `confirmable`, `confirmed` (`{look_around, stations}`, null where
    nothing is confirmed) and `law` (the general note). Confirming is the person's act through
    `POST /radio/look_around` with `acknowledge`; nothing under `/setup` confirms a class.
  - `GET /setup/ready`: `goals` (`verdict` `ready`, `ready_online`, `needs_download`,
    `needs_receiver`, `needs_choice`, `declined` or `cant`, `words`, `missing`, `needs_gb`),
    `jobs` (each job of the downloads step: `declinable`, `declined`, `state`, `words`,
    `models` with the recommended first, `source`, where it runs, `built_in` for now, and
    `sources`, every place it can run: `built_in`, and `program` and `online` too for the
    assistant's jobs, `rules_in_words` and `summaries`, `setup.job_sources`), `order` (each
    model's `why`, `batch`, `unlocks`, `recommended`, `state`, `bytes`, `cumulative_gb`, licence
    fields; models queued beside the recommended come after them, `recommended` false:
    the speech detector and the music filter together in batch 0, then speech, translator,
    writer), `first` (the first set that makes a goal work, and `time` only from a speed a
    running download measured), `nothing_installed`, `on_this_mac`, `needs_internet`,
    `receivers`, `languages`, `disk_free_gb`, `queue`. Built on `admin.models_plan`.
  - `POST /setup/downloads` `{ids?}` queues the order's missing models one batch after another
    (`setup.DownloadQueue`, through `Downloads.start`: a licence or disk refusal is kept in
    `refused` and the next goes on); `GET` and `DELETE` read and stop it.
- **The terms of use** (`terms.py`; text `docs/TERMS.md`, packaged as the guide `terms`, with
  a version line, "Version 1 · 29 November 2026"). `GET /setup/terms`: `heading`,
  `what_changed` (with an older version accepted, the lines `terms.WHAT_CHANGED` gives the new
  one; else null), `summary`
  (the three lines the page and the Terminal show above the text), `question`, `markdown`,
  `sections`, `version`, `sha256`, `accepted`, `changed`, `accepted_at`, `via`,
  `accepted_previous` (`{version, at}` of an older text accepted), `required`, `gates`.
  `POST /setup/terms/accept` `{version, sha256, via}` records `[setup.terms]` `{version,
  sha256, accepted_at, via, token}` (`via`: `page`, `cli`, `env` or `api`; `token`: the API
  token's id, once the API has tokens), logged (`terms_accepted`); 409 `terms_changed` unless
  both are the current text's. `WAVESCRIBE_ACCEPT_TERMS=1` accepts the current text at serve's
  start and before a command the gate covers (`via` env). The gate, `terms.terms_needed(action)`,
  covers `terms.GATED`, on (`terms.ENFORCED`): until accepted nothing receives (`receiver`: the
  routes that open one, `/radio/scan`, `/radio/look`, `/radio/tune`, `/live/<id>`,
  `/live/<id>/scan`, `/receivers/<id>/move`, `/receivers/<id>/monitor`,
  `/radio/receivers/<id>/check`; `listen`: a station only played, `/hear`), processes
  (`station`: a station starting to write; `assistant`: `POST /api/ask` and `/api/digest`,
  scheduled summaries, `/stations/<id>/translate-later`),
  downloads (`download`: `Downloads.start`, `/setup/downloads`) or sends (`send`: a feed
  token's read of what was said, webhooks, pushes and mesh messages, `/outputs/<id>/test`).
  Each refuses with 409 `{error, code: "terms"}`; in the Terminal, a command the gate covers
  (`set_defaults(terms_action=…)`, checked in `cli.main`) asks `[y/N]` when there is a person to
  ask, and a refusal from `serve` asks the same and tries again. At the start of `serve`,
  stations that would need it are held (`terms_hold`) and start once accepted. What runs carries
  on when the text changes (`carrying_on`): a restart resumes it while an older version was
  accepted, and so do outputs, feed readers and scheduled summaries set up before; the last
  guards (the `rtl_sdr` pipe, `rtl_power` and the RDS scan) refuse only when nothing was ever
  accepted. Open: `serve`, the page, the guides and the terms, `doctor`, the station directory,
  the settings. The journey's `terms` step is done only by accepting.
- **Alerts:** keyword and LLM rules ("Words to listen for", "Describe it in your words"), a
  try-it box, term suggestions in each station language, actions per severity, voices. While
  no model can read for the rules (none loaded, or a translator that only translates), the
  rules view's `llm` (`LlmRuleChecker.status`) has `code` `no_llm` from the start, not only
  once a check was tried, and an `error` (what Health shows) while there is a rule in words;
  the page says above the rules which ones don't run or go unchecked.
  Suggestions (`POST /api/manage/rules/suggest`, `rules/suggest.py`) ask the LLM one language
  at a time, each a job in its queue where questions go (priority 0.4), with a reply budget of
  40 + 16 tokens per word asked for (3 per term, 6 to 20) and two minutes for the whole
  request; the words of a cut reply that are whole are kept, and a word not in its language's
  script (that of the language's own name in CLDR, or of any script CLDR has it in) is left
  out. The answer has `terms` ({language: words}), `languages` ({language: {words,
  why, dropped, message}}, `why` one of `cut`, `unreadable`, `busy`, `timeout`, `no_llm`,
  `none`, `script`, or null), `count`, `empty`, `message`, `note` and `at`; with no word at all
  it is a 400 whose `error` says why: `code` `no_suggestions` with the same fields beside it,
  or `no_llm` when the run has no LLM to ask.
- **Display:** the theme, the look and the waterfall's colours, kept in this browser; the one
  page of Settings that other devices have.
- **Storage and privacy:** how long text and audio are kept, the audio cap, and what is kept
  of each kind of radio.
- **Connections:** webhooks and live pushes, a test button, the delivery log; under *For other
  programs*, feed tokens and this node's name and URL.
- **Health:** resources with an hour of history, per-station lag, queues, loaded models, disk.

Its API (`/api/manage/…`, `web/api.py`, helpers in `admin.py`) only answers the machine itself,
even under `--lan`, and every request needs the `X-Wavescribe` header, reads too (some reach the
network or open a receiver, and another site could request them as an image). Every request must
name the machine in `Host` (else 421: DNS rebinding); other machines may also use a `.local` name
or the public URL's host. Pushing to `/feed/v1/ingest`
needs a `push` token and JSON even from the machine, since any page open in its browser could
post a plain form there.

**Network use.** Runtime is local by default. The network is used only by:

- a click on the page, from the machine itself (LAN viewers can't trigger any of these):
  - a model download, run as a `wavescribe models fetch <id>` child process, which is stopped
    when `serve` stops;
  - a Hugging Face search, or adding one of its results (its card is read again), anonymous
    GETs to the public API;
  - a Radio Browser search or snapshot refresh;
  - checking a stream or playlist URL, and recording 20 s of it to detect its language;
  - hearing a stream URL before it is kept (*Hear it*), which stops 5 s after nobody listens;
- what the user configured: the stations' streams, outputs (text and metadata only, to URLs
  the user entered, or to the mesh node the user named, through the `meshtastic` program) and
  remote stations;
- another place the person chose for the assistant (MODELS.md, "Run a job somewhere else"): a
  model program on another computer of theirs, or an online service with their key. It gets
  only lines of kinds of radio that may go online: broadcast, and another kind only once the
  person has turned it on and confirmed that kind (`send_out`). At each call it checks that
  where the assistant runs and what may go online haven't changed since the prompt was made
  (`outside/gate.py`).

Everything else (transcription, translation, search, alerts, the page itself, and Ask while it
runs built in or in a program on this Mac) works with no network at all. The online model
catalogue lists only models whose licence is clear, sorted
into the same tiers as `models.toml` (LICENSING.md, "Online model catalogue"); a model with no
licence never appears and stays bring-your-own. Catalogue models added from the page go to
`config/models.catalog.toml`, pinned to the commit they were found at and marked untested; the
server reads the licence again from the model card at that commit (`catalog.models.model_at`)
and ignores whatever licence the request carries. Their downloads take only weights, settings,
tokenizer and vocabulary files (`registry.CATALOG_FILES`), never code, and a repo whose settings
name code of its own (`auto_map`, or the hub's `custom_code` tag) is neither offered nor loaded
(`registry.refuse_own_code`, also for a download from an earlier version); bring-your-own
(`config/models.local.toml`) is the way to run one.

**Feed, outputs and remote stations** ([FEED.md](FEED.md) is the reference). One JSON shape
per event (`events.py`, version 1: `utterance`, `alert`, `batch`) serves all three:

- `/feed/v1` (`web/feed.py`) pulls it: Server-Sent Events, JSON, NDJSON or CSV exports,
  stations, node info, `/healthz` and Prometheus `/metrics`. Lines finish out of order (a
  translation that waited, a re-check), so a stream's event id is a resume point
  (`feed.Cursor`): just below the oldest line still in flight, plus the ids sent past it. The
  hub notes a segment id in flight in the same step as the store gives it
  (`WebHub.store_transcript`) and queues each final line with where things stood
  (`feed.Mark`); a resuming stream replays the lines final by then and gets the rest live, each
  once. Clients skip a line a resume sends again by its id (`events.Seen`).
- `Output`s push it to webhooks. Alerts on their way are kept in the store until they are
  delivered (`Outputs` and the `outbox` table): `Outputs` reads the outbox once, at start,
  and from then on each output's thread holds its waiting alerts in memory (`_Worker._alerts`,
  which `Outputs.status()` reports as `alerts_waiting` and `alerts_oldest_age_s`, with
  `alerts_expired` and `alerts_dropped` counted since the output started) and writes through:
  a row before the first try, its tries and next try after a failed round, its removal after
  the request. A crash between the request and the removal sends the alert again with the same
  delivery id; nothing in between loses it. The store's writes are serialised by its own lock
  on its one connection, as every other writer's. Closing stops the threads, waits up to 2 s
  for requests on their way, and leaves the rows.
- A remote station follows another Wavescribe's feed (`remote.py`), or is created by that
  machine's pushes to `/feed/v1/ingest`. Each machine has a random id (`App.node_id`, kept in
  ui.toml) in its events' `node.id`; a line passed on carries the ids it passed through
  (`via`, from `App.via`, which remembers each remote station's path in memory). Ingest and
  the follower refuse a line that passed through this machine or more than 8 machines
  (`Heard.refused_by`), which ends the echo between two machines that push to each other.

Feed tokens (scopes `read`, `push`) guard other machines once the first one exists, and any
request through a proxy always (FEED.md, "Who can read what"); the machine itself needs none to
read, and a push always needs one. They go in the `Authorization` header;
a client that can't set one trades a read token for a one-time, 60-second stream ticket
(`POST /feed/v1/ticket`, `feed.Tickets`, kept in memory only) for `?ticket=`. `?token=` still
works and is logged as a warning. A stream let in by a token is held by it (`WebHub.hold`):
deleting the token (`WebHub.revoke`) ends those streams at once and voids its tickets.

Remote text is checked field by field (`remote.read_utterance`) and then goes through
`Pipeline.ingest` with the privacy class its events carry (never looser than a `privacy` the
station's config gives it), so it is stored, searched, asked about and checked by
**this** machine's rules like local text. Rules match its source-language text; translations
are added only for languages it didn't arrive with. The feed carries no audio: `audio_url`
(`/api/segments/<id>/audio.wav`) points back to the machine that recorded it.

**Unknown keys are refused.** `alerts.toml` takes `[delivery]`, `[speak.<lang>]`, `[[rule]]`,
`[actions]` and `[digest]`, and each takes only its own keys; a rule takes those of its `kind`
(`RULE_KEYS` in `rules/__init__.py`). Anything else, a misspelt `kind` included, stops the load
with the key and where it is ("rule water: unknown keys ['min_mention']; a keyword rule takes
[…]"), as the stations file does: a misspelt key would otherwise run as its default without a
word. `serve`, `listen`, `doctor` and `alerts check` all say it. Rules and settings saved from
the page are checked the same way (a 400 that names the key); what the server adds to a rule
for the page (`origin`, `enabled`) is dropped when the rule comes back.

**Rules from the page.** A keyword rule is the same as in `alerts.toml`, with terms per
language. A rule with `verify = true` has each hit held at low severity until the LLM confirms
it in context; a hit the LLM says isn't real stays there. A rule never goes silent because its
check couldn't run: when the check doesn't answer (no LLM loaded, its queue full, a failure,
an unreadable reply, or no verdict within 90 s), the hit is raised all the same, marked as not
checked, with "not checked by the LLM: …" as its reason. The rule's `unverified` says how:

- `lower` (the default): one severity below the hit's own (critical → high → medium → low).
  Whoever switched `verify` on asked for matches to be confirmed, so an unconfirmed one is
  worth less to them, and it still reaches them.
- `announce`: at the hit's own severity.
- `hold`: not until the check answers. It is asked again 30 s after the try that didn't
  answer, then twice as long each time, which is five tries at most: a model that fails every
  time isn't asked for ever. 10 minutes after the hit was heard it is raised as `lower` would
  raise it, so a held hit can't be lost: that is time for a model to load or a digest to
  finish, and inside the default cooldown, so the hit joins the alert it opened (with a
  `cooldown_minutes` under 10 it opens another). At most 32 hits are held, each with its
  utterance; one more raises the oldest, and stopping Wavescribe raises them all.

The alert says so in `checked` (`Alert.checked`, the store's `alerts.checked`, the event,
CAP's `checked` parameter): true when the LLM confirmed the match the alert's severity comes
from, false when that match was raised without its answer, null otherwise (a rule without
`verify`, or no answer yet). A later match changes it only when it asks for a higher severity,
or was confirmed at the same one. A notification's title says ", not checked" after the
severity ("MEDIUM, not checked · water · …"), as do the `log` action's line (`checked`) and
the first line of a `text` output; nothing is added to what is spoken. `LlmRuleChecker.status()`
(`llm_rules` in `/api/manage/status`) counts since the start, under `verify`: `confirmed` and
`rejected` (checks that answered), `not_run` by why (`timeout`, `failed`, `queue_full`,
`no_model`; a held hit counts once for each try) and `held` (now); `unchecked` is the hits
raised without an answer. `listen` and `alerts replay` have no LLM: there `verify` isn't in
force, a hit is raised at its rule's severity, and `checked` stays null.

An LLM rule (`kind = "llm"`, `rules/llm.py`) is a sentence ("people are told to
leave their homes"). Each station's source text is collected and checked against every LLM
rule about every 45 s (or at 1,500 characters), as one prompt. The pass is queued behind
everything else the model does, so it runs when nothing else wants the model; after 60 s
(`RULES_PUT_OFF_S`) it goes ahead of the station lines and of a digest's next call (see
Overload). Its lines are in the job from the start, so a pass that waits reads the same lines
later and skips none. A backlog of station lines makes way for it: when the queue is full it
is queued ahead of them at once. A
check that still can't be queued is counted against its station (`dropped.rules`) and makes the
load `overloaded`: alerts may be missed. A match comes back with a one-line reason, the utterance it
rests on and the exact words of it the LLM relied on (`words`, up to 4 passages of 300
characters), and goes through the same Alerter as keyword hits (cooldown, `min_mentions`,
actions). The words are marked only where they occur in the utterance as written, runs of
whitespace counting as one (`quote_spans`): they become the hit's `spans`, stored as a keyword
hit's are, and `exact_words` is true. Words that aren't in the utterance, or none, mark
nothing (`spans` empty, `exact_words` false): no highlight is made up, and the page says the
model gave no exact words. The LLM reads the source text, never a translation, and its reply never becomes the
announced text. Page rules with the id of a file rule replace it; file rules can be switched off
from the page but not deleted.

**Receivers.**

- *Dongles:* `rtl_test` lists the plugged-in dongles and their serials.
- *Spectrum:* computed only while someone watches. The page polls it and each poll extends a
  3 s window. It is a 2,048-point FFT of the IQ already flowing, averaged into 512 bins every
  0.4 s; the page draws it as a line and a waterfall. A **monitor** keeps a dongle running with
  no station on it, to check the antenna and gain before adding stations.
- *Dropouts:* `RtlSdrDevice.trouble` (`unplugged`, `busy`, `stalled`, `failed`) comes from how
  rtl_sdr ended and what it said (`sdr.missing`, `sdr.claimed`). It changes once per spell of
  trouble. The log says a spell when it starts, when its kind changes and when it ends
  (`receiver_trouble`, `receiver_back` with its tries), and once every `STILL_S` (an hour) while
  it lasts (`receiver_still`: trouble, tries, registry looks, since), never at each try: a run is
  said to connect at its first samples, one that sent none ends and reconnects only in a debug
  line, and rtl_sdr's lines that the dongle's last run said too go to debug. The spell and the
  last run's lines are kept by serial (`sdr._spells`, `_said_last`), across the devices made for
  it. Listeners (`sdr.on_trouble`) hear it on the dongle's thread. A dongle that can't run
  (`CANT_RUN`) is retried at most
  `TROUBLE_RETRY_S` apart; one open but silent for `STALL_S` is restarted, its channels kept. The
  keeper listens (`Keeper._heard` wakes its worker thread, which reconciles): `receivers()`
  gives the writer such a receiver as not connected (unplugged, failed) or held by another
  program (busy); `_take_over` sends free receivers where they cover the stations it leaves
  waiting (`_cover_plan`, radio/cover.py). Those are `Keeper._stranded`: waiting `unplugged`,
  or `held` where no receiver that would hear them is held by a scan, the hand tuner or a look,
  so a receiver another program holds is covered as an unplugged one is, pinned stations too
  (a scan or the hand tuner pauses on purpose; `_ask_look` has a look give a receiver up). A
  receiver the person sets aside (`Keeper.set_aside`, `POST /api/manage/receivers/<id>/set-aside`,
  saved as `set_aside` in its overrides) is held by `SET_ASIDE`: covered as one another program
  holds, except the stations pinned to it, which wait; `reconcile` stops or moves what runs there,
  and the dongle layer opens it for nothing (`sdr.set_aside`: `shared_device` and the scan's rtl
  tools refuse it, the dongle loop doesn't start rtl_sdr). A receiver lent to Hear it or to a
  look elsewhere (`Ear.lent_to`) is held, but still writes what its window holds where the loan
  has it (`Keeper.lent`, `Receiver.lent`/`writes` in radio/writer.py): `receivers()` gives it the
  loan's centre, `effective_config(lent=…)` places stations as heard from there (`bind` rebinds
  when a station's dongle centre differs, `_misplaced`), and `reconcile` neither moves it nor
  stops its window's stations; the rest wait (`no_receiver`). The loan's own stations are not
  among what it paused, and carrying the loan on asks nothing about them (`Ear._asked`). The
  person's act on a lent receiver settles it (radio/service.py): an add or start its window
  hears keeps the loan as the place (`Ear.keep_loan`, the answer's `loan_kept`), else the loan
  ends (`Ear.end_loan`); `admin.update_device` refuses a held receiver as `move_receiver` does
  (`refuse_held`, code `held`). A
  receiver is sent as a move of the keeper's (`kept_taken_over`; it
  sets `since` and the saved place, not `Keeper.last`, which only the person's moves set, so
  Undo never takes back a cover or a return). Each one sent remembers its cover
  (`Keeper.covering`: where it was first, the receivers its stations wait on, those stations),
  saved with its place as `covering_from_mhz`, `covering_for` and `covering_stations` in
  `[device_overrides.<id>]` of `config/ui.toml` and read back at the start. A cover is a
  temporary pin: `Keeper.assignment` pins its stations, where the person pinned them to no
  receiver (`None` or `any`), to their home for `writer.assign` (`Keeper._homes`): a receiver
  it covers for that runs (`sdr.has_sent` since the start and no `trouble_of`: plugged in again,
  or let go by the other program, and tried by `_recheck`) and whose window
  holds them (`covers`), so they go home as pinned stations do; while one of those isn't known
  to run or not (after a restart: `_undecided`, neither samples nor a trouble yet), the
  covering receiver, so they stay put. `Keeper.go_back` (each reconcile, after `_take_over`)
  moves a covering receiver that writes nothing back there, as a move of the keeper's
  (`kept_returned`); it waits while the receiver isn't free (its trouble, a scan, a claim, the
  hand tuner) or the receiver covered for is undecided, and forgets the cover when the person
  moves it (`Keeper.moved` without `by_keeper`: the page's move, Undo, the settings form), pins
  one of its stations to another receiver, or it writes a station it wasn't sent for and that
  isn't pinned to a receiver it covers for. The person's move of a covering receiver also
  records `Keeper.moved_off` (the receivers it covered for, its stations; `kept_moved_off`):
  `_cover_plan` places the other free receivers first and that one only for stations not in it;
  `Keeper.left_waiting` gives the move's answer its `waiting` (the cover's stations that wait,
  `unplugged` or `held`, and that the plan sends no receiver to, read after the move's own
  reconcile, so it holds while paused too); `Keeper.words` says "Waits for A: you moved B, which
  was covering it, elsewhere." for them. The person's next move of that receiver lifts it
  (`moved`), and so do the hand tuner's tune and a scan's start (`keeper.lift`); `bind` ends it
  once every receiver it covered for runs (`_end_moved_off`). It isn't saved. `Keeper.begin`
  (the first bind) decides nothing: it starts the worker, which looks at an undecided receiver
  as `_recheck` does a troubled one
  (the USB registry, else a try kept on until samples come) and reconciles once it is known.
  `App.stop_station` of a station on a covering receiver only wakes the worker (`Keeper.wake`),
  which waits for the station's source to end before it reconciles, off the request thread.
  The radio views give the cover as `covering` (`{"for", "back_to_mhz"}` or null).
  `_wait_for` keeps a `SpectrumMonitor` on a dongle that stations wait for, so that it keeps
  being tried, and lets go of it when none does. Whatever
  keeps such a dongle on (a waiting station, a view), macOS's USB registry is read before it is
  started again (`RtlSdrDevice._still_cant_run`; `holders.plainly`, below): while it plainly
  says the dongle is still gone or held, rtl_sdr isn't started (a look, counted), and it is
  looked at again `TROUBLE_RETRY_S` later. A dongle's
  `CANT_RUN` trouble is kept by serial when its device is let go (`sdr.trouble_of`) and cleared
  only when samples come, so a receiver that can't run never reads as free meanwhile (it would
  hand waiting stations from one such receiver to another and back). `Keeper._recheck` looks
  at each one nothing else tries (no waiter, no view looked at in `VIEW_IDLE_S`) every
  `TROUBLE_RETRY_S`, whoever looks at the page: macOS's USB registry (`holders.on_usb`, nothing
  opened) says whether it is there and whether another program holds it (`sdr.note_trouble`:
  `unplugged` or `busy`); one that is there and free is tried, kept on at the dongle's own
  retry pace until it sends samples or goes; where the registry can't be read it is tried.
  `holders.plainly` judges only plain answers: a serial on no USB device is `unplugged`, one
  another program holds is `busy`; a serial two dongles share is held only when both are, a USB
  device not known as an RTL-SDR still counts as there, a serial that starts or ends another's
  counts as that one (the rtl tools open it so), and a bare index (`sdr.index_only`) is never
  judged, so each of those is tried. `sdr.device_arg` never lets a serial that reads as an
  index (the factory 00000001) open the dongle at that index while its own isn't on USB.
  `waiting_on` names the one receiver each waiting station waits for (of those the reason is
  about: its pin, then the receiver it was last put on, then config order); `words` gives its
  `waiting_why` from that receiver, and Radio and My setup list the station under it
  (`listed_on`). When the dongle is back,
  the writer keeps what another receiver took over with it (`writing`); a pin brings its
  station back. A view
  (radio/views.py) of a dongle that can't run is let go and not tried again sooner than
  `TROUBLE_RETRY_S`. The page fixture's `plug/<serial>` files (`FAKE_RTL_PLUG`) make the
  stand-in rtl_sdr drop out.
- *Checking a receiver's setup:* `radio/check.py` runs seven steps in order (usb, open,
  tuner, hears, overload, interference, shared) and stops at the first problem, except that a line on a kept station goes on to the last step; each step has a
  `finding` code and its `numbers`, and the page and `doctor --receiver` word them. It looks at
  the world through a `Probe` (the USB registry, `rtl_power` sweeps, RDS names), which tests
  replace. `RadioService.start_check` claims the receiver, pauses what runs on it as a scan does
  (`_pause`), and `holding` names the check to `Keeper.held_by` until it lets the receiver go;
  then `_resume` starts everything again. A look around, the ear, the hand tuner, a scan and
  paused listening refuse it with a code (`_refuse_check`). `doctor --receiver` asks a running
  serve to check (`POST`, then polls), else runs the same `Check` itself.
- *Sessions and waterfalls:* every dongle the serve app opens (`sdr.shared_device`, through
  `sdr.on_new_device`, which `App` sets) gets a `ReceiverSession` (radio/receiver.py) that
  *watches* it (`RtlSdrDevice.watch`): fed after the channels, it never starts the dongle nor
  keeps it on (`in_use` counts channels only). It runs the open detector over the window and
  keeps a ring of waterfall lines, and skips blocks when feeding them falls behind.
  `radio/views.py` answers `GET /api/manage/radio/receivers/<id>/waterfall` from the ring (the
  lines after `since`, at most the last 30 s, base64, lowest frequency first, a byte a slot whose
  levels top out at 254; 255 is no value, which `/api/v1` gives a slot within 15 kHz of a kind
  of radio the token may not be given). A receiver a look
  around names FM stations with has no session: `scan.name_fm` hands each quarter second of IQ
  it decodes (`on_iq`) to the look's `receiver.IqLines`, which makes the detector's frames
  from it and cuts them into lines with the session's own `LineCut`; the answer then says
  `looking: "naming"` and draws those, a new place per cluster. A free receiver
  asked for is opened by a `SpectrumMonitor` held in `Views` (not the user's `_monitors`), at
  its saved centre and gain, under `App._lock` after checking pause, `held_elsewhere`,
  `Keeper.held_by` and the hand tuner; a reaper lets it go 10 s after the last request. `App.views`
  (like `App.radio` and `App.live`) is made once, under one lock (`App._part`): the page asks for
  every receiver's waterfall at the same moment, and a second `Views` would keep its view open,
  unseen. A claim
  (`Keeper.claim`) and `App.pause` close such a view at once, waiting for rtl_sdr to let the
  dongle go; `App.close` closes them for good. `RadioService.receivers` adds `tunes_mhz`
  (`bandplan.tuner_ranges`), `tuner`/`tuner_checked` (null/false until tuners are asked) and
  `session` (`ReceiverSession.status`: `settling`, `deaf`) while the dongle is in use, and
  `hears_nothing` (as `admin.receivers_view` does). That is counted from the looks the session
  makes anyway, in its window's part of a band in `FM_BANDS` (`_fm_part`, set at each move,
  none under `FM_LEAST_HZ`, 2 MHz; never DAB, whose blocks are mostly unused in any area, nor
  DVB-T, wider than the window, which raises the floor evenly): a look with a wide signal or a
  steady carrier (`OpenWatch.steady_hz`) there clears it; one with neither adds the time since
  the last such look; a deaf look or a landing after a gap at the same place stops the clock
  (`_empty_last`); a move clears it. At `HEARS_NOTHING_S` (300 s) it is `{"since": <the first
  empty look>}`, logged once each way (`receiver_hears_nothing`). `view`
  adds `groups` (`scope.offered`, `open` when no class needs a confirmation) and `look_around`
  (`RadioService.look_around`).
- *Look around* (`radio/scope.py`, `RadioService.set_look_around`, `_look_plan`, `_look`): the
  choice is `[radio.look_around] groups` in ui.toml; choosing any group asks nothing, since a
  sweep finds where signals are, never what they carry. `look_refusal` is the one check, made
  when the choice is set, when the view is drawn and again when a look around starts (the region
  may have changed): an unknown group or a group the region doesn't offer, each a refusal with
  its code; a choice is never narrowed. `scope.runs` turns the scope's bands into stretches to
  sweep: between two band edges (of every band of the region a receiver tunes) the narrowest
  band owns the stretch, as `bandplan.lookup` decides; the stretches the scope's bands own are
  joined where they touch, never across a gap. So a band outside the scope inside one of its
  bands (the 433 MHz devices inside 70 cm, business radio inside marine VHF) is cut out. Each run
  is swept half a channel wider where free spectrum borders it, and carries its `room`, how far
  a sweep may reach before a band outside the scope: `scan.sweep(room=)` keeps the second run
  that fills in the hops' centres inside it, shifted up or down a quarter of a hop, or leaves the
  centres bridged where neither fits. `_look_plan` clamps the runs to the tuner's span, as a scan
  of everything is, and names the groups actually looked at. `scan.scan_runs` sweeps each run at
  the finest bin its bands want (`run_bin`: the smallest of `bin_for` over its bands), keeps the
  signals inside its bands' edges (a channel whose edge reaches a stricter band takes its class;
  a private find stays in memory only, `Catalog`), then names FM from RDS over all of them at once. Progress counts the hops of every run, a
  narrowband run's second run included. Cancel is checked between runs and, as in every sweep,
  within one. The catalogue judges `missing` only inside the runs (`Catalog.record(ranges=)`),
  and each run is saved as a scan file of its own (`Catalog.save_scan(part=)`, `-01` …), so a
  still of one band is cut from that band's sweep.
- *One look over every free receiver* (`radio/look.py`, `RadioService.start_look`): its own job
  beside the scan's (`RadioService._look_job`), on its own threads. `free_for_look` is the one rule
  for which receivers it may take, at the start and whenever runs wait: connected, no `held_by`
  (claims, a scan, the hand tuner, a look, another program), writing no station (`Keeper.writing`),
  not covering (`covering_of`), no spectrum monitor, not open by hand (`live.is_open`), not the
  ear's, no trouble, not held elsewhere per the USB registry, and never while paused. Each receiver
  is taken as a scan takes one: claimed (`claiming`, which lets a view or the ear go), checked again
  under the claim, and `forget_device` until the dongle is closed; from then `Keeper.held_by` says
  "a look around" (`RadioService.holding`), so nothing starts on it, a move is refused (`held`), and
  a scan or the hand tuner on it is refused (`looking`). Its runs are a pool: each receiver's thread
  takes the longest waiting run its tuner reaches entirely (`Receiver.tunes`; a run none of the
  configured receivers reaches is `left_out` at once), sweeps it with `scan.scan_runs([run])` (so it
  names its own FM; its `rtl_power` says the tuner if it wasn't known, and a run that tuner turns
  out not to reach goes back to the pool, its sweep dropped: `_beyond`, and the supervisor leaves
  out any waiting run no receiver reaches as their tuners are known now: `_unreached`; a sweep of
  FM broadcast, always on the air, that doesn't hear it, `look.hears`: under `HEARS_MIN` = 3
  stations at the scan's 8 dB margin and fewer than `HEARS_NAMED` = 2 named (distinct by PI),
  puts its finds aside (`Part.aside`) and marks its run `handed_on`, in neither total, with a
  new run for the same stretch that bars it and those before it, `Part.barred`, for a receiver
  held or free now; a sweep that hears, or the last there is (`_unreached` drops a retry no
  receiver may take any more), settles the stretch, `_settle`: handing on and naming are two
  rules, and a receiver is named (`heard_nothing`) only if it found no station there or another
  found clearly more (heard it, or `CLEARLY_MORE` = 3 stations more); a named one's sweep is never
  kept, and the best of the others' is, with the stations the rest found besides (one station
  within `SAME_STATION_HZ`), as its own run, done and moved last (it takes the last run's `k`:
  the page shows a stretch by its last run), so receivers that all found the same little are
  named by no one; `Part.instead` marks one that swept after a named one and heard it or found
  clearly more, the only one the note says looked there instead), then takes the next run
  (`_next`, with its tuner as known then) or, with none in its reach, is let go in that same step
  under the look's lock and wakes the keeper (`_freed`), and only then hands the finds to the
  heard list, a saved scan and the marks (`RadioService.keep_finds`): longest first over a shared
  pool is the balanced split, and it absorbs a receiver leaving or coming free. `_first` takes
  the first run in the person's order instead (`LookPlan.rank`: the groups' order as chosen,
  kept so by `set_look_around`, broadcast first by default) where list-scheduling the waiting
  runs in that order (`schedule(in_order=True)`) is no longer than longest first: always with
  one receiver. A look with one receiver (`/radio/scan`, `look_around`) sweeps in
  `LookPlan.sweep_order` and keeps its parts lowest first. A receiver is
  taken with its first run (`_pick` under the lock), so the look never holds one without a run;
  `holds` and the view's `receivers` read the same `workers`, so `looking` and the look's list
  never disagree (one stopped and not yet let go is listed `letting_go`).
  A supervisor thread takes receivers that come free while
  runs wait (every 2 s) and ends the look once no run waits, no receiver works and no finds are
  still being kept (`_keeping`). `DELETE` and pause (`App._let_go`) set every receiver's cancel flag: `rtl_power`
  and `rtl_sdr` are killed and waited for. Serve's end (`App.close` → `RadioService.close`) cancels
  the one-receiver scan too and waits up to 10 s for both; an rtl tool a scan started
  (`scan._started`) that still runs then is terminated, then killed after 2 s (`scan.stop_all`). A
  kept station always wins: `Keeper._take_over` calls `_ask_look` with the cover plan it made. Kept
  stations waiting `HELD` whose window a look receiver holds, or waiting `UNPLUGGED` that the plan
  doesn't place, make the look give up one receiver (`Look.give_up`, under the keeper's lock, which
  only sets that receiver's cancel flag): one that would write them, else one that `cover()` can
  place for them, else, when no receiver is free at all, any. One at a time (`look_receivers` is
  empty while one is being given up). Its run goes back to the pool; once `rtl_power` has ended its
  thread lets the receiver go and calls `Keeper.wake`, and that reconcile sends it to cover (the
  keeper's usual cover, `covering` and the way back included). A receiver given up isn't taken again
  while any of the stations it was given up for still waits. A look with no receiver working whose
  last hop swept or stretch done is `WAIT_MAX_S` (10 minutes) old stops waiting (`_stop_waiting`):
  what still waits is `unswept`, and the groups of it with nothing swept move to `not_looked`, so
  the one look slot comes free. A confirmation taken back (`RadioService.withdraw`) unticks every
  group that holds the class in any region (the band plan, not just the region's offers) and calls
  `Look.withdraw`: under the look's lock the plan's `confirmed` loses the class (so `keeps`, read at
  filter time, keeps no find of it), each stretch not done holding a band of those groups is
  `withdrawn` and its sweep's own stop event set (each sweep has one, `Part.stop`, which giving up
  and cancelling set too; a withdrawn sweep ends with `Cancelled` and its receiver goes on to the
  next), and the bands of other groups it held become new stretches (`runs_within`, the clamp
  `_look_plan` uses). The one-receiver look (`/radio/scan`) can't drop runs midway, so it is
  cancelled when it looks in those groups. The estimate (`look_estimate`) is `look.schedule`
  (longest first over the free receivers) of `scan.run_seconds` (`sweep_seconds`: rtl_power's own
  pace, 0.5 s to open, 40 ms a hop, passes until the whole-second interval is over, a one-second
  second run at fine bins), plus `naming_seconds` per FM run for the FM stations the heard list
  knows there (12.5 s per cluster): `estimate_kind` `about`. Where FM is to be named and none of it
  is known, every channel of the run's FM band is counted, so every dongle-wide cluster of it
  (ten for 87.5–108 MHz): an upper bound, `at_most`. Null only when no receiver is free. On the
  stand-in rtl_power at rtl_power's pace it came within 5 % for sweeps. On real FM the sweeps
  matched (3.1–3.8 s for 10 hops), and naming took 12.5 s per cluster, the 12 s cap, as nearly
  every cluster holds a station that sends no RDS or is too weak to read: so a cluster counts
  12.5 s (it was 8.5 s, and that look ran a minute past "a few seconds left"). That estimate is
  said before the look starts and kept; while it runs, `left_s` is
  `look.schedule` again over the receivers it holds of each counted stretch's `Part.left_s`: the
  sweep less what is swept, then naming as guessed (`naming_guess`, the estimate's own count)
  until `name_fm` reports its clusters, then 12.5 s per listen left; a stretch handed on to
  another receiver counts again as that receiver's to sweep.
- *The walk* (`radio/walk.py`, a look's `walk`): after the quick pass, the look takes the free
  receivers again, each with a monitor so its own session (radio/receiver.py) draws, and moves
  them window by window (`RtlSdrDevice.move`) over what was swept: every window of a stretch of up
  to 16, else those the pass found something in. Each landing and look goes to the marks as on any
  free receiver; a walking receiver counts as free for probes (`RadioService.looked_with`). The
  dwell (settled, looked, 2 s, up to 20 s while a probe is due) is set from constants, unmeasured.
- *Stations you can add from here* (`radio/plan.py`, `GET`/`POST /api/manage/radio/plan`,
  `/api/v1/radio/plan`, `wavescribe radio plan`): pure planning over the heard list's finds, then
  the app's wiring. `finds_of` makes finds of the entries (`kind` from the RDS programme type, by
  the region's table; `same_as` for a programme heard on several frequencies, by PI, else name).
  `Setup` holds the receivers it may use: `free_for_look`'s (a look's own count as free, `role =
  "look"` doesn't; `plan.role` is the one place the role is read) and those writing kept
  stations, which `radio/cover.py` leaves where they are. `propose` is the rule, greedy in its
  order: a find joins while `cover` still places every one chosen and the Mac has `room`.
  `plan` is `cover` on a choice, then each other find's status: fits too, fits instead of one
  moving window's finds (`cover` again without them), or a reason; `more` is `cover` with as
  many extra receivers as it takes. Words at every level come from here, never composed by the
  page. `keep` plans again (a sent placement is never trusted; `plan_id` refuses a changed plan),
  moves with `admin.move_receiver` (a person's move: Undo works) and adds each find with
  `RadioService.tune` on `device = "any"`, so Add as a station's refusals and confirmations apply; a kind
  that asks first is listed only when `may_listen` (listening to the kind confirmed,
  radio/confirmations.py) and kept only once it is; the page's `acknowledge` at that moment
  confirms listening to the kind (`by` page or cli), and `/api/v1/radio/plan` never does. `App.capacity` reads `[[measured_capacity]]` from
  models.toml (`MeasuredCapacity`, `ModelRegistry.capacity_for`: the same chip, no more memory
  than this Mac): what isn't measured caps nothing, and the machine isn't asked while there is
  no entry.
- *The ear* (`radio/ear.py`, `App.ear`): one per serve app (made once, under `App._ear_lock`, however
  many requests ask for it first), its audio the hub's `ear` tap (no
  station may have that id: `config.EAR_ID`). It never moves a receiver. A kept station on the
  frequency is played as it is: `Hub.on_audio` feeds its chunks to the ear's tap too, and
  `Hub.stop_station` tells the ear first (`kept_stopped`), which then rides the receiver if it
  still runs, or stops. Elsewhere an `EarReceiver` (a `LiveReceiver`) is attached as a channel
  to a dongle in use, not in trouble and not held, whose window holds the frequency off the
  centre spike; it keeps the dongle on, so the keeper moves that dongle in place
  (`RtlSdrDevice.move`) rather than reopening it. Where no running dongle holds it, `play` (under
  `App._lock`, never `kept_stopped`) opens a free one whose saved window holds it, as `Views`
  does: not in use, not `CANT_RUN`, not held by the keeper (a scan, the hand tuner) or another
  program (`RadioService.held_elsewhere`), afresh where it is saved (`sdr.forget_device`, then
  `shared_device`); as the dongle's only channel the ear's leaving lets it go. A watcher thread
  stops an ear whose tap has had no listener for `UNHEARD_S` (30 s; `unheard`), counted afresh
  at each `play`. It stops itself on the dongle's thread when
  the window no longer holds it (`moved`) or the dongle can't run (`unplugged`, or `replaced`
  when another program has it). A new ear is attached before the old one is let go, under
  `App._lock`, so a dongle only the ear kept on stays on. `Keeper.claim` and `App.pause` let it
  go; classes confirmed for it are remembered for the run. The hub's status carries `ear`
  (`Ear.view`), which `for_lan` drops. All its audio, an `EarReceiver`'s and a kept station's
  (`Hub.on_audio`), goes out through `Ear.feed`, which every `LEVEL_EVERY_S` (0.25 s) reads
  what it hears from its receiver's waterfall (`radio/hearing.py`, a `Hearing` per `play`).
  The measure: the highest bin within ±20 kHz of the frequency in wide FM (± half the channel in
  NFM and AM), in the mean of the last second of lines, over those lines' median (the window's
  floor); not a mean over the channel, where a weak station's power near its carrier would read
  as noise. Two real-receiver loans (an indoor whip at 20 dB gain, 2026-11-28) read a strong
  station at 23.8 dB, then 19.8 (18.7–21.5); a weak one at 15.0, then 15.2 (90% of reads under
  16.7); an empty frequency at −0.5, then −0.2. So `noise` under 6 dB, `clear` from 18, `weak`
  between; the level's word is left only 3 dB past its edge, and the word said changes once it
  has held 1 s (the first is said at once). The two mistakes aren't equal: "weak" over clean
  audio is a false statement, while nothing said over a hissy station costs nothing. So in wide
  FM `weak` also needs hissy audio, and an unsure measure says `clear`. Hissy (`hiss_db`, over
  the last 2 s the ear played): the quietest tenth of the 6–7.5 kHz band, in 64 ms pieces, over
  the median power, counting only pieces within 20 dB of the loudest (a pause is not hiss); on
  from −21 dB, off under −24. On the second loan over 2 s windows: the strong station −36.8 to
  −23.0 dB, the weak one −22.4 to −15.3, the empty frequency about −12. NFM and AM use the
  level alone. While it is `noise` the audio
  goes out 12 dB lower, ramped over 50 ms both ways; `weak` and `clear` are never lowered, and a
  closed squelch stays silence. `nearest_mark` (only over noise) is the nearest `here` or
  `active` broadcast or amateur mark held by the same receiver's window, the frequency's own left
  out.
- *Hear whoever talks* (`Ear.scan`, `/api/manage/ear/scan`) is the hand tuner's scan on the ear:
  an `EarReceiver` attached with a `live.Scan` set, so `LiveReceiver._scan_step` runs on each of
  its blocks and retunes it in place; no thread or timer of its own. `live.ScanAsk` checks the
  channels for both (the hand tuner's `start_scan` too): those the window holds off its centre,
  each class through the caller's check (the ear's `_check_class`), spurs locked out, the rest
  counted in `Scan.skipped`. `_scan_on` picks the receiver among those `play` may ride or open
  (`_running`, `_free`): the ear's own if its window holds any channel, else the one holding the
  most, a running one first; it never moves one, and says why when none fits (`band`, or
  `looking`, `held`, `no_receiver` for the one that holds them). A hold or release calls
  `Ear._scanned` on the dongle's thread: on a hold the state follows the demodulator (`mhz`,
  class) and a fresh `Hearing` is judged only after `LEVEL_S`, so the start of a voice isn't
  turned down as the quiet before it; the status is published in a short-lived thread, as an
  ending is. A move's first block (`first`) drops the channels the new window doesn't hold
  (`EarReceiver._refit`). The scan lives on the `EarReceiver`, so it ends with it, whatever ends
  the ear; a look around never takes its receiver (`free_for_look` counts the ear's).
- *History:* `App.history` (radio/history.py) is fed by the `MarkKeeper` (each session's
  ended narrow transmissions and noted signals, each settled look's wide signals, each sweep's
  finds), by `watch.subscribe` (private radio's catches, as `said`), by `sdr.on_trouble` and
  `sdr.on_level` (a level period's worst clipped share, on the dongle's thread), and by its own
  thread, which beats every minute from `history.on_air` (the pipeline's connected stations,
  `Keeper.writing`, each receiver's `sdr.trouble_of`) and writes. Everything that reaches it on
  a dongle's thread stays in memory. `GET /api/manage/radio/events` merges the rows with what is
  in memory, the catches and the radio alerts (by id, no words), drops rows of a class whose
  keeping is off now, and joins spans per zoom (`bucket_s`), at most `EVENTS_MAX`.
- *Found* (radio/found.py): one row per place, merged at read time from the marks view, the
  heard catalogue's entries (one within a mark's reach is that mark's) and the notes with
  `saved` (a place saved by hand: `Catalog.note(saved=True)`); id = the frequency in Hz; newest
  first; paged (`LIMIT` 200, at most 1000). Nothing is stored for it alone. `forget` dismisses
  the mark, forgets the catalogue entry and unsaves the note; `check` calls
  `RadioService.check_places` (a look over the windows that cover the places), refused as
  `start_look` is. v1 filters rows by the token's classes before paging, as for marks.
- *Marks:* `App._session_for` wires each session's `on_seen`, `on_look`, `on_land`,
  `on_shape` and the probe's `choose_probe` (given the dongle's whole window: each mode's own
  margin is the chooser's, `dsp.in_band`, so broadcast FM sits 120 kHz inside its edges and a
  narrow channel 60 kHz), `on_probe`, `on_probe_refused` (a probe its demodulator refuses is a
  try of that place: none starts for `GAP_S`, and a place refused `TRIES` times waits
  `AGAIN_S`) and `keep_probing` (radio/probe.py:
  a receiver free or writing stations (`PROBE_ON`, its window as it is) listening for a moment
  to a find nobody kept, nothing kept, in memory only, but speech or music heard, which
  `MarkKeeper._heard` (`Prober.on_heard`) puts on the mark (`Mark.sound`, the marks table's
  `sound`, schema 18: `speech`, `music` or `speech:<language>`) so it is written and read back
  as the mark is. Where the gate heard speech, `MarkKeeper._identify` (`Prober.identify`) asks
  a Whisper the ASR thread has loaded already (`Pipeline.loaded_asr`; never loaded for this) for
  `identify_language` through `Pipeline.request_asr` at `IDENTIFY_PRIORITY` (after re-checks),
  one at a time, on a kind a probe may hear now; `ladder.sounds_like` keeps a language at
  `SOUNDS_P` (0.8) or more, else none ("speech");
  chosen on the dongle's thread from what `MarkKeeper._refresh` reads every 5 s on its own
  thread, so the dongle's thread takes no app lock) (on the dongle's thread) to one `MarkKeeper` (radio/marking.py, `App.marks`), which holds the
  `Marks` of radio/marks.py. `GET /api/manage/radio/marks` adds what only the app knows:
  `held_by` from the windows of the dongles in use with a session and no trouble (centre ±
  rate/2 less the narrow margin, the mark's whole width inside), each receiver's latest `Look`
  (dropped when it lands), `steady_ignored` from the sessions' `lines_known`, and names from the
  heard catalogue (entries' `user_name` or RDS `name`, and `Catalog.notes`; read at most every
  10 s; its broadcast FM entries become `Marks.known`). Private and digital marks go out as
  `seen`, a digital one never named. Past `MARKS_MAX` (2,000) `Marks._bound` lets go the idle
  narrow and AM marks seen longest ago, then idle wide ones, never one held or active, counting
  them (`let_go` in the view, this run). Each one's place is kept as a `Gone` (thin, at most
  `LET_GO_MAX` = 10,000, the earliest let go first; not a dismissed mark's), written and read
  back by the marks' own rules (`rows`, `drop_unkept`) as `let_go` rows; a mark made within a
  mark's reach of one takes its id and first sighting and is not new. A ghost seen again clears `dismissed`. Each sighting is
  matched where its mark is placed, at its channel's centre (`marks.snapped`): a weak station
  measured off its raster is the same mark at every look. A station on the air when a window
  lands is in the floors the detector learns there; in a band whose plan has only wide signals,
  one too weak to stand out as a wide hump (it shows only its middle) has the floor under it put
  back to the window's level (`OpenWatch._first_lines`), so it is noted as quickly as one that
  comes on after (synthetic IQ: within 1.2 s from 9 dB as the detector measures it, where under
  about 12 dB it was never noted while the window stayed; empty bands, landed on again and
  again with the dongle's untruths, still give nothing). Elsewhere the floors stay as learnt:
  where a carrier is the signal (airband), one keyed before the window landed is no transmission
  starting. `on_land`
  passes the window's edges, and each settled look adds the time since the receiver's last
  look, when both heard, to every 100 kHz of its window (`Marks._looked`; time away and the
  time about a deaf look are none). A mark is `new` at a place never found before, whatever
  found it: none there in what is kept (marks read back, `Mark.kept`, are never new), none let
  go there at the cap, no steady station the heard catalogue knew. It `appeared` (came on the
  air while watched) only where that time had reached `SETTLE_S` (300 s), since what is noted
  sooner may have been on the air all along; a window holding marks read back from the store
  has had its time. Each finished sweep stretch (the latest `SWEEP_NEWS_MAX`, 40) and each
  receiver's latest look keep their `news` (`Marks.news`): the marks found new, back, still
  there, and the wide ones not seen (a sweep: wide marks whole in the stretch it didn't find; a
  look: those it missed, ghosts already left out); the view lists only ids of its own marks
  (`news_of`), so v1's filter by class reaches the news too, and a mark quiet until its kind
  is confirmed (`QUIET_UNTIL_CONFIRMED`) is neither `new` nor `appeared` and is only ever
  counted still there. A
  band's `only`
  (bands.toml) is the one kind of signal its plan has: the session's detector gives
  `only = "wide"` bands (broadcast FM, DAB, DVB-T) `OpenBand(lines_only=True)`, so a narrow
  carrier there never starts a transmission and is a known line or nothing; a wide sighting in
  an `only = "narrow"` band (airband, marine, PMR446) is never marked (`marks.out_of_place`),
  and the page's answer counts those in each receiver's latest look as `wide_ignored`. The
  keeper writes
  `Marks.rows` (the classes whose text is kept, the store's own text retention where a class has
  none) every 120 s and at `App.close` (`Store.save_marks` replaces the table, and drops the rows
  of a class kept nowhere as things are then), and reads them back at the first session,
  dropping those no class keeps now (`Marks.drop_unkept`). `Store.prune_marks`, with the store's
  other prunes, removes rows past their class's days (all of a class kept nowhere): at start, and
  within a minute of a change to what is kept.
  A sweep's finds (a look around, per run, and a scan of a band: `RadioService._marks_from`)
  go to `MarkKeeper.swept`: the wide signals the sweep saw whole (`scan.wide_signals`: a stretch
  within 6 dB of its peak over the floor, smoothed to 10 kHz, at least `ladder.WIDE_HZ` wide,
  with its reach, as far as it stands over the floor by the margin less 3 dB), and the
  `find_signals` finds outside every wide one's reach (`find_signals` measures within a band's
  channel, so a wide signal among narrow channels shows there as narrow ones); not spurs. `Marks.swept` takes each `Found` as one
  sighting: a wide one is noted and seen in one look with no receiver (`_seen_in(m, None, t)`:
  `held_by` untouched), a narrow one a short transmission at the sweep's time (left alone while
  a receiver follows one there). A sweep is no look: no `_missed_in`, no looking time, and
  `_make(swept=True)` treats a place never looked at as one with no looking time, so a sweep's
  find is new where nothing was found before, and `appeared` only where `_looked` already
  reached `SETTLE_S`. A wide mark a sweep made has
  `first_snr_db = 0` and `swept = True` until a detector notes it (`_wide`), which sets its
  strength: rtl_power's averaging sees weaker stations than the detector notes, and a mark too
  weak for the detector would be missed in every look. The view's `wide_ignored` adds the latest
  sweep's out-of-place wide finds of each stretch swept (`MarkKeeper._sweeps`, at most 64), only
  where no running receiver's window is (its own latest look counts there).
- *Retuning* (new centre, gain or sample rate): stops the dongle's stations, closes it, reopens
  it with the new settings and restarts the stations that were running.

**Resources** (`system.py`): a snapshot every 15 s, kept for an hour, with no sudo. It covers:

- the process's memory footprint (the Activity Monitor number), CPU and its children;
- system memory and pressure, swap, CPU;
- GPU use and memory (`ioreg`);
- power draw and battery (`ioreg` AppleSmartBattery);
- free disk, database and audio sizes;
- network throughput.

`/api/manage/status` adds `memory` (`system.process_memory`): the footprint and its peak since
the start (`rusage_info_v4`'s `phys_footprint` and `lifetime_max_phys_footprint`; elsewhere
`ru_maxrss` for the peak), with MLX's own counters for arrays in use, its cache and its peak
(`mlxmem.counters`, read only once something has imported MLX), in GB, and the budget
Settings → Languages counts against (`catalog.models.machine().budget_gb`, read on a Mac only
once MLX is in use, since the machine's GPU limit is read through it) with `over_budget`.
Health says it in one line under the meters, "more than this Mac's 10 GB budget for Wavescribe"
when it is over, and leaves the line out for a server that doesn't send `memory`.

**Running unattended** (`service.py`, `wavescribe service install|uninstall|status`). A
per-user launchd LaunchAgent, `~/Library/LaunchAgents/io.github.kaspler.wavescribe.plist`, runs
`caffeinate -i <the environment's python> -m wavescribe serve <options>` in the home it was
installed with, at login and at install:

- The project environment's Python runs directly, not `uv run`, so a restart never syncs or
  reaches the network.
- The home, absolute and resolved, is the plist's `WorkingDirectory` and its
  `WAVESCRIBE_HOME`; `--home` itself is left out of the serve options it records.
- `caffeinate -i` holds an idle-sleep assertion while serve runs. It passes SIGTERM on to serve
  and exits with serve's exit code (checked), so launchd stops it cleanly and still sees a
  crash. It doesn't prevent clamshell sleep.
- `KeepAlive` with `SuccessfulExit = false` restarts any failure, no sooner than 30 s after the
  previous start (`ThrottleInterval`), so a broken config costs one short start every 30 s.
  `ExitTimeOut` gives serve 30 s to close. `ProcessType = Interactive` lifts the light CPU and
  I/O limits launchd puts on agents by default.
- stdout and stderr go to `data/logs/service.log` (start-up, warnings, tracebacks). launchd
  doesn't rotate it: each install moves one over 10 MB aside to `service.log.1`, and serve does
  the same while it runs (`service.watch_log`, once a minute, only when its stderr is that
  file). It renames the file and points its stdout and stderr at a new `service.log` (`dup2`,
  with a first line saying where the earlier lines are), so no line is lost and a crash's
  traceback lands in the current file; the two files hold about 20 MB at most. A lock
  (`log.FD_LOCK`) keeps it from crossing `native_stderr`, which points descriptor 2 elsewhere
  for a moment. `PATH` gets the folders of
  ffmpeg and the rtl tools; the locale and the model folders' variables are copied over.
- `install` takes serve's options (its parser is serve's), parses them back with serve's
  parser, and first checks the stations, page settings, alerts and port, so a mistake shows at
  install rather than as a restart loop. Installing again replaces the running agent.
- Every launchctl call (`print`, `enable`, `bootstrap`, `bootout` in `gui/<uid>`) goes through
  the `Launchd` interface; the tests use a fake and a temporary home.

**Self-check** (`doctor.py`, `wavescribe doctor`). Read-only and offline; each finding is ok,
warn, fail (exit code 1) or skip, with a next step for each problem, as text or JSON lines:

- tools: ffmpeg runs `-version`; rtl_sdr and rtl_power are only checked on disk (their
  Homebrew version from the Cellar path), since running one opens a dongle;
- Python, the environment and the libraries Wavescribe requires (package metadata, no imports);
- the stations, page settings and alerts through the loaders serve uses, so the errors are
  serve's;
- the models each configured station and language needs, resolved like the pipeline's plan
  against the registry and the local caches, with the command that downloads or accepts each;
- receivers: RTL2832U dongles from macOS's USB registry (`ioreg -p IOUSB`, never opened) against
  each `[[device]]` serial; duplicate serials are flagged;
- free disk against the retention limits (speech audio cap, text at about 7.75 MB a day per
  station, models still to download), and whether `data/` is writable;
- the port: its listener from `lsof` and `ps` (this machine's service, another Wavescribe, or
  another program), then serve's own probe bind. `serve` and `service install` word a taken
  port the same way (`doctor.port_taken`): a Wavescribe already running, with its page's
  address; another program, named; or, where lsof can't see the listener, only that the port
  is in use;
- the voices of spoken alerts from `say -v ?`;
- the background service (`launchctl print`) and sleep (`pmset -g`).

Commands go through a `Host` interface whose real implementation refuses the rtl tools. With
no options given, doctor checks the installed service's.

### The API for programs (`/api/v1`)

[API.md](API.md) is the reference; this is how it is built. `web/v1/table.py` holds one route
table: each route is declared once with `route()` (method, path, token scope, a name, a summary,
query parameters, body and answer schemas, an example, its refusal codes, and `covers`: the
`/api/manage` routes it stands for), and `handle()` serves it from the same server as the page.
A route does what the page's route does by calling the same function (`table.manage`, or
`web/api.py`'s handler itself), so nothing is written twice. Each request: the route is found;
the token is checked (`App.token_entry`; scopes in `app.SCOPE_GRANTS`: `control` includes `read`,
`admin` includes `control`; `push` is apart); a `control` or `admin` token without `remote` is
taken only from loopback and never through a proxy (`Handler._here`), for the feed too
(`App.token_id(..., here=False)`), and doesn't count for `tokens_required`; a bucket per token
(`Limiter`: 5 a second, 30 at once) answers 429; the query and body are checked against the
route's schemas (`web/v1/schema.py`, a small JSON Schema subset that fails on a keyword it
doesn't check; bodies up to 16 KiB); a `Refusal` from the code becomes 409 with its code (403
for `not_given`: aimed at a kind of radio the token isn't given), a `NotFound` 404. One audit
line per request (`wavescribe.api.audit`): the declared route, status, token id, scope, loopback
or other, and `act=` for a confirmation (`Call.needs`), never a query
or body. What was heard follows `Call.exports()`: what may leave this machine, unless the token
is `all_kept` and the request is this machine's. What a request is given of radio follows
`bandplan.kind_given` (a kind this version doesn't know counts as private) and
`bandplan.may_tell_where` (`may_tell_range` for a range). `web/v1/given.py` holds the helpers the
edge shares: a station, a find or a mark of a kind not given left out (`hidden_stations`,
`found`), a frequency told where its kind is given (`told_at`) and a range swept only where every
kind over it is (`range_told`), a level whose slot is within 15 kHz of such a kind (as far as
a narrowband signal reaches, `bandplan.EDGE_HZ`) with no value (`withheld_bins`), and what a
request aims at such a kind refused (`aimed`, 403 `not_given`). The
route modules apply them (`web/v1/radio.py`'s `_*_open`, `tuner.py`'s `_hand_open`); the domain
applies the rules itself through its `kinds=` (`radio/found.py`, `radio/words.py`, `radio/plan.py`,
`radio/marking.py`, `config.out_of_reach_words`, `App.update_station`); a station to be added is
judged by the kind it would be made in (`config.station_kind`, in `station_aimed`). `table._run`
leaves the hidden stations out of
every answer and refusal (`stations_out`) but the settings' own lists of stations (a rule's, an
output's, the digest schedule's: a route's `settings`, given as saved, so that one sent back as
read changes nothing), says each `out_of_reach` as the token may be told it (`reach_said`), and
answers a hidden station's routes 404. The live events (`/events`) go through `event_out`: an
alert first heard on a hidden station is left out whole, as `GET /alerts` leaves it, and every
other event leaves hidden stations out of its lists.
Confirming a kind of radio is its own route
(`/stations/{id}/confirm`, `/radio/confirmations/{kind}/listen`) and needs `admin`; no other
request confirms one (`acknowledge` in a body is left out: `_acknowledged`, `_plain`); starting an
unconfirmed station is 409 `unconfirmed` with `confirm`, the route. `web/v1/parity.py` lists
every page route the API doesn't cover, with the reason (`PAGE`: the page's own screens;
`MISSING`), and `tests/test_api_v1.py` fails when a page route is neither covered nor listed.
What was heard (`web/v1/heard.py`: utterances, search, ask, alerts, events) is read and
streamed by the feed's own code (`feed._select`, `feed.events`), given the API's rule for what may
be read (`leaving`: `Call.exports`, None for all) instead of what may leave; `feed.events`
writes NDJSON too (`lines`, `_write_line`), and each utterance and alert carries
`untrusted: true` (`extra`). `/ask` waits for the whole answer (`ASK_TIMEOUT_S`) behind the
page's own slots (`hub.asks`) and a bucket per token (3 a minute); a token holds at most 4
streams (`Limiter.open_stream`). `web/v1/openapi.py` makes the OpenAPI 3.1 description from the table (served at
`/api/v1/openapi.json` without a token; `python -m wavescribe.web.v1` prints it), and a test
fails when the committed `docs/openapi.json` differs from it.
The settings (`web/v1/settings.py`: this Wavescribe, retention, home languages, models and
licences, rules, alert delivery, digests, outputs, tokens) and finding internet stations
(`web/v1/find.py`) call the page's handlers in `web/api.py`; a path part has its own schema
(`Route.path_params`, else `ID`) and one that doesn't fit is 404. Accepting a licence, retention
and tokens append to `Call.acts` (`accept_licence`, `retention`, `token`). A licence not yet
accepted is 409 `licence` with `accept`, the route. A token makes or revokes only tokens within
itself (`settings._within`: its scopes and `push`, `all_kept` and `remote` only if it has them),
never an `admin` one: that is `wavescribe token`'s, on the machine. `table.STARTS` is the
refusal codes every route that starts something shares, declared once.
Tokens are made by `wavescribe token` with the control key (`--out` writes a 0600 file,
`write_token_file`), or on the page. The page's Ask assistant doesn't use the API or a token.

### Radio: scanning, narrowband channels and RDS

[RADIO.md](RADIO.md) is the user's guide; this is how it works.

**Demodulators** (`dsp/`, numpy and scipy, one `rtl_sdr` pipe per dongle shared by every channel
on it):

- `wfm.py`: broadcast FM. `WfmDemodulator.mpx()` returns the multiplex (±75 kHz deviation = ±1)
  at 240 kHz, which `on_mpx` hands to the RDS decoder before de-emphasis and the audio chain.
- `channel.py`: NFM and AM. A frequency-translating polyphase decimator (complex taps
  `h·e^{jωk}`, about 2% of an M1 Max core per channel at 2.4 MS/s) brings the channel to 48 kHz, a
  channel filter cuts it to its width, then:
  - **NFM**: discriminator, 750 µs de-emphasis (unity at 300 Hz), a sixth-order elliptic 300 Hz
    high-pass for CTCSS, a 3.8 kHz voice low-pass, and a **noise squelch**. The discriminator's
    noise above 0.72 × the channel width falls when a carrier arrives, at any level; it is
    compared with the noise-alone level computed for that width: open 11 dB under it, stay open
    6 dB under it, gone within 3 dB of it, per 10 ms block.
  - **AM**: envelope over its own average (automatic gain), and a **carrier squelch** from a
    100 ms FFT: the strongest bin within ±3 kHz against the channel's median, open at 16 dB,
    stay at 13 dB.
  - A fixed `squelch_db` overrides either. When the carrier goes the audio is muted at once (it
    runs 20 ms behind the squelch and fades over 5 ms); the 0.6 s hang only bridges a weak
    signal that flutters. The AM carrier squelch still holds 0.6 s.
  - A narrowband channel must sit at least one channel width from the device's centre: the DC
    spike there holds a squelch open (measured up to 0.55 of the width). The config refuses it;
    the hand tuner and a scan move the receiver, and the ear (Radio's Hear it) offers a receiver
    and a centre that hold it off the spike. `ppm` on a `[[device]]` corrects the dongle's
    crystal error (`rtl_sdr -p`, `rtl_power -p`).
- `rds.py`: 57 kHz mixed down from a lookup table (57/240 = 19/80), decimated to 9.6 kHz, the
  carrier phase from squaring, a biphase matched filter, symbol timing per 2048-sample chunk,
  differential decoding and block sync by syndrome. Any single wrong bit or two adjacent ones are
  corrected. The PI counts after two matching groups, and a group counts only for a station whose
  PI has repeated (those before wait, up to `WAITING`, and count once it does; one with another
  PI in block A doesn't count): an empty channel's noise passes the odd block, error correction
  "repairs" more, and an hour of it made dozens of groups with random flags (a programme type, TP,
  TA) and never a repeated PI. The TP/TA flags then count after two matching groups; the name,
  programme type and each alternative frequency need to be seen twice; a radiotext segment counts once it has
  come twice running, so a text changed without the A/B flag replaces the old one, and a short
  text with no end mark ends where two passes agree. Groups 0A/0B (name, TA, music/speech, the
  decoder identification's stereo bit, AF), 1A (extended country code), 2A/2B (radiotext), 3A
  (the announcement of RadioText Plus, AID 4BD7, on the group it then uses), 4A (clock time)
  and 10A (programme type name); EON (14A/B) and the programme item number aren't read. The
  module docstring lists what each field needs before it is reported; the clock needs two
  groups that agree with each other and with the bits received between them. On a synthetic
  multiplex, 97% of groups decode at 0 dB SNR in the 4.8 kHz RDS band and half at -5 dB.
  Measured on an M1 Max: decoding takes about 6 ms of one core per second of signal, and the
  bit and group stage 23 µs per group (a station sends about 11 a second), 1.2 µs of it for the
  fields after the name, radiotext and AF.
- `radio/rds_changes.py`: `Pipeline._capture` looks at each new RDS reading of a source
  (`SourceHealth.rds`) and `RdsChanges.observe` keeps what changed among the fields the
  decoder has confirmed (in its `seen`), the last 2,000 of all stations, in memory. Each change
  goes to `on_rds`, which the server publishes as an `rds` event: to the page, to
  `/feed/v1/events` and `/api/v1/events` with `events=rds` (filtered as `stations`, and by
  `for_lan` and the exports to what may be read), and `GET /api/v1/rds/changes` reads the kept
  ones (`web/v1/rds.py`). The radio catalogue keeps a frequency's RDS without what is of the
  moment (`VOLATILE_RDS`: the clock, `seen`, TA, music/speech, RadioText Plus).

**Scanning** (`radio/scan.py`). `rtl_power -c 20% -1` sweeps the range. The bin follows the band
(a twentieth of an FM channel, a fifth of a narrow one; about 25 000 bins for a free range), and
the integration time scales with the hops. `rtl_power` prints every hop at once when its pass
ends, so it is read against a deadline: silent for 10 s plus three sweeps' worth of time (the
integration time, or 50 ms a hop when that is longer), it has stalled and is killed, and the scan
fails with an error that says so. A cancelled scan kills it within 0.1 s. librtlsdr reports a
tuner that didn't lock on stderr, but `rtl_power` reports no progress hop by hop, so neither the
order nor the timing of the message places it. A message that names a frequency (the LO, the
hop's centre plus an IF of up to 4.57 MHz, or the centre itself on zero-IF tuners) makes the hops
it can be **gaps** (`Sweep.gaps`): bridged, and no signal or spur is taken there. The usual
`[R82XX] PLL not locked!` names none: the sweep carries a warning (`Sweep.warnings`, logged, and
in the spectrum the page and `data/radio/scans/` get) that its whole range may be wrong. Messages
before the gain is set are the tuner's filter calibration at start-up and don't count. The
dongle's DC offset at each hop's centre is
bridged over about 3 kHz from either side, where a narrow carrier would be lost (always the same
channels, since the hops fall in the same places). At 5 kHz bins or finer a second run, with the
hops a quarter of a hop away and rtl_power's shortest interval (1 s), fills each centre in,
matched in level to the readings either side. `rtl_power -c` can't make hops overlap instead: it
only discards each hop's edges, and the hops still tile the range. With the fake's timing (0.5 s
to open the dongle, 40 ms a hop) the second run adds about 2 s to a narrowband sweep (PMR446 2.7
to 4.4 s, the airband 4.0 to 5.8 s); FM, at 10 kHz bins, has one run. The noise floor is a 20th-percentile filter over about
2 MHz, taken within each hop, so a crowded band doesn't lift it and a hop that reads louder than
its neighbours doesn't turn into a row of signals. Peaks 8 dB above it are signals. Each signal's
centre is measured on a spectrum smoothed to a tenth of its band's channel, then snapped to the
band's raster or channel list; its width is where its power above the floor stays within 6 dB of
its peak. Narrow lines on odd multiples of a 2.4 MHz clock are marked as another receiver's
clock (`clock_hz`), never deleted. FM signals are grouped so that each group fits one 2.4 MS/s recording with 140 kHz to spare
at both edges, which puts its stations at most 2.12 MHz apart (`clusters()`), and every station in
a group is demodulated at once from that recording, until each has a stable name or 12 s pass.
A **watch** repeats the sweep, keeps the maximum per bin and counts the sweeps each channel was
busy in. **Spurs** are learnt per serial with the antenna disconnected: lines in both of two
sweeps at bins of at most 6 kHz (`SPUR_BIN_HZ`: 512-bin FFTs, 5.47 kHz over a whole-range hop).
The default 86.8 kHz bins of a whole-range sweep bury narrow lines under 12 dB more noise.
rtl_power reads 16 384 bytes per hop whatever the bin, so the finer sweep takes no longer, and
still averages 16 FFTs per bin. Each entry in `spurs.json` records its `bin_hz`; entries
without one should be learnt again.

**Band plans and privacy** (`radio/bands.toml`, `radio/bandplan.py`). Each band has edges,
regions (`cept`, ITU 1-3, `jp`), a mode (and `region_mode` where a region's differs: CB is NFM
under CEPT, AM elsewhere; `region_bands()` and `lookup()` give the band as the region uses it),
a raster or channel list and a class: `broadcast`,
`amateur`, `utility`, `private` or `digital`. `lookup()` takes the narrowest band of the region;
a band any region marks digital counts as digital everywhere; an unlisted frequency is private.
A channel's class is the strictest of every band its edges reach (`channel_width()`: 200 kHz for
FM, else the band's channel or raster, 25 kHz unlisted; callers can pass `width_hz`), so a
channel straddling a boundary takes the stricter side's class, keeping its own band's raster,
mode and name. Unlisted spectrum doesn't count at the edges: FM's band ends on its outermost
channel's centre, and its edge mustn't make it private.
Each class has a `Policy` (`needs_ack`, `text_days`, `audio`, `export`, `online`); `needs_ack` is the
`listen` confirmation, utility and private only.
With no region chosen (`AUTO`), the page and `radio bands` list the bands of the locale's
region, but `lookup()` takes the band of any region with the strictest class: a locale says how
a Mac is set up, not where it is. The defaults are cautious; the user changes all but
`needs_ack`, in `[radio.policy.<class>]` of the stations file and on the page (`config/ui.toml`, laid over the file).
`confirmations.put_in_effect()` puts them into effect at startup and on every reload, each kind
held to what the person confirmed in the same step, so no reader sees a policy beyond what was
confirmed. Each change puts a new table in place of the one before, whole, never
emptying and refilling it: every module reads the table in effect (`bandplan.POLICIES`) when it
uses it, so it sees a change at once, and one reading it on another thread keeps the table it
took, from before the change or after it.

**Confirmations** (`radio/confirmations.py`). Three acts, each confirmed once per kind, at the
moment it is needed, in one sentence (`says`, the only wording, used by the page, the CLI, the
API's refusals and the assistant): `listen` (utility and private), `keep_more` (more than the
default: longer text for utility, private and digital, sound for every kind but broadcast) and
`send_out` (every kind but broadcast). They are kept in ui.toml as `[radio.confirmed.<kind>]
<act> = {at, by}` (`by`: page, cli, earlier version) and in the stations file as
`[radio.confirmed] <kind> = [acts]` (only the file takes those back); `CONFIRMED` holds them in
effect. `clamp()` makes `POLICIES` the effective policies: without `keep_more`, sound off and text
back to the default (a longer time kept before the upgrade is `HELD`, never deleted, until the
person confirms or answers); without `send_out`, `export` off. `CHOSEN` keeps what the person
chose, so the page shows what waits (`held`, `lines()`). `RadioService.set_policy` refuses a
change that needs an act not confirmed (`Unconfirmed`, code `unconfirmed`, with `act`, `says`
and `confirm`). `config.radio_policy` is the one listen gate: a station's own `acknowledge`
(true, or the kinds a stations file names), else the kind's `listen`; a page station whose kind
isn't confirmed is built switched off (`Station.unconfirmed`), and withdrawing `listen` stops
its stations, the ear and hand-tuned receivers of the kind (`withdraw_confirmation` says what in
`stopped`). Withdrawing `keep_more` clamps the kind back to its default days (`back_before`;
amateur's `keep_more` is its sound alone) and removes all its kept sound in the background
(`Store.drop_sound`), so the take-back undoes what the tick gave; a file the archive finishes
after that isn't kept (`Store._saved` checks the class's `audio`). What a take-back would do is
said before it is done (`confirmations.taking_back`, from `Store.taken_back`'s counts and the
kind's stations; `RadioService.confirmations` adds it to the view, keep_more's counted at most
every `BACK_S`), with the number the take-back answers as `count` (`taking_back_count`, from
the same `_taking_back`, so the two can't disagree; keep_more's is all it removes, 0 exactly
when its sentence says it removes nothing). `migrate()` runs once (`version`): every kind confirmed on a page station, in an
override, in a file station's `acknowledge` or for looking around becomes the kind's `listen`
("earlier version"), page stations lose `acknowledge`, and a longer text time of a kind not
meant for the public is held. The policies are enforced where text goes:

| Where | What |
|---|---|
| `config.radio_policy()` | utility and private need the kind's `listen`, or a station's own `acknowledge` (true, or the kinds a stations file gives it, so a move to a kind never confirmed asks again), while a class kept stricter after a change of region (`privacy_floor`) runs on the confirmation it had; digital asks nothing: it is tuned with the analogue demodulators only, with no digital decoder and no decryption |
| `Store.add_transcript()` | `text_days = "never"` (0 inside the code): nothing written; `audio` false: no clip; every row carries the class it was heard under (`segments.privacy`, `broadcast` included; NULL only in rows from before schema 6); with `text_days` > 0, `prune_short_lived()` removes it and its audio past the class's current retention, after a restart, a retune or the station's deletion, and also when the user shortens it later. Alerts of such classes lose quote, terms, reason and translations at the same age. The `log` alert action leaves such alerts' words out |
| `Outputs`, `/feed/v1`, remote followers, digests, mesh | text only where `export`; an alert heard only on utility, private or digital radio not confirmed for `send_out` doesn't leave (`Exports.silent`, `alert()` gives None); other alerts from stations without `export` go out as `redact_alert()` (rule, time, station; no words, terms or audio) |
| The `outbox` (alerts waiting for an output) | a row holds the event as it is sent, so nothing that doesn't leave anyway. Words go to disk only while the store would keep them: an alert quoting a class with `text_days = "never"`, or past its class's days, waits in memory only, and `Store.prune_outbox()` removes a waiting row when its words pass their class's days (from the alert's first mention, as for the alert's own quote) or the store's text retention; the output goes on trying from memory. At start, a row whose words may no longer leave (the station is gone, or its class stopped exporting) is rewritten without them before it is sent |
| The page, for other machines (`--lan`) | stations without `export` don't exist for them: `WebHub.exports()` (`bandplan.Exports`) decides for every read path, from the row's stored class and the stations configured now (a deleted station's rows stay here), and leaves them out of the state, history, search, live events, live and archived audio and Ask, and their alerts arrive redacted. Receivers tuned by hand and spectrum monitors never reach another machine |
| `Alerter` | where the kind's text isn't kept (`quotable`: `text_days` 0), the quote and the spoken text are replaced by a fixed phrase |
| The assistant, off this Mac (`outside/`) | anything but a program on this Mac running the model here (another computer, the user's own included; an online service; a model the program runs elsewhere) gets only broadcast and the classes whose `online` the user turned on and confirmed for `send_out` (`confirmations.effective` clamps `online` as it does `export`, and `bandplan.online_exports` asks for the confirmation again; `manage.set_online` refuses `unconfirmed` without it; withdrawing `send_out` bumps the assistant's epoch). `bandplan.online_exports` is applied where Ask and digests choose lines and checked again at each call (`Assistant._hold`); a rule job about another station stays on the built-in model; every kind but broadcast, private and digital included, is off until switched on and confirmed (nothing hard-forbidden; `manage.online_warning` is the plain words beside each switch) |
| The log (`wavescribe.jsonl`) | a line that gives a frequency, a receiver's centre or a range swept or looked at carries it only for a class whose text is kept, through `bandplan.logged_where` (a class it doesn't know counts as private): `logged_centre` takes the class at a receiver's centre, `logged_range` a range's strictest class (`strictest_over`); the centre of a receiver lent to Hear it (`ear_loan`) or taken by the hand tuner (`live_open`) goes by the class heard there, a fixed offset from it. For the other classes the line keeps the rest (a watch's counts, for one) and leaves where out. A station's id is not covered: one made of a frequency takes its id from its name, which says its band and channel or its frequency unless the person names it, and a line that names a station (`station=`, the lists in `kept_written`) gives that id as it is |

**Catalogue** (`radio/catalog.py`). `data/radio/heard.json`, keyed by frequency: band, class,
level, first and last heard, how often, RDS for broadcast only, a name the user gave. Spurs and
digital signals are not kept. Private finds follow private text's retention: while it is 0
(the default) `Catalog.record` holds them in memory only (`_unkept`, at most `MAX_UNKEPT`, the
longest unheard let go), `entries()` and `notes()` merge them in, and `save_scan` writes the
scan through `left_out()` (private signals dropped, the spectrum flat at the median of the rest
wherever a point's slot reaches private radio under the scan's region, `private_points()`; no
file when every point does), holding the whole scan in memory (`_recent`) for `last_scan()` and
the stills (`stills.still(..., held)`). `Catalog.prune(days, region, carry=...)` brings the
files in line with the setting: 0 takes private entries and private radio out of every saved
scan (`private_left_out` marks one done), into memory with `carry` (a change of setting) or
not (`App.keep_finds_pruned`, called by `cmd_serve` at start: what an earlier version wrote);
N days writes what memory holds and drops what is past them. `RadioService.prune_finds` runs it
on every policy change and, registered in `Store.pruners`, with each of the store's prunes. The last 20 scans' spectra are in `data/radio/scans/`, each with
its time, the receiver that made it (`device` id and `serial`), `what` it was asked to scan (the
band's name, "the whole tuner range", or "88 to 108 MHz"; `wavescribe radio scan` labels its
scans the same way), its length and the signals found. The page gets the latest as
`last_scan` in `GET /api/manage/radio`; one saved without `device` and `what` has
them as null, and its `device` is filled in from its serial while a receiver has that serial.

**The page** (`radio/service.py`, `/api/manage/radio…`): one background scan at a time. A
receiver with running stations or a spectrum monitor is refused with what holds it, unless the
page sends `pause: true`: they stop for the scan and start again when it ends. Dongles on USB
that no receiver uses are listed with `rtl_test -d no-such-dongle`, which prints the list and
opens none; one `rtl_test` at a time (`sdr.list_dongles`), and the page's screens asking
together share one listing, kept 5 s (`sdr.recent_dongles`). Output that is neither rtl_test's
device list nor its word that none is found is no listing: `sdr.listing_failure` says why,
`sdr.last_listing_error` keeps it, and the views give it as `listing`, with `usb_seen` and
`usb_held` from the registry reading `held_elsewhere` already keeps (`holders.Held.seen`;
docs/RADIO.md, "When no receiver shows"). `busy` names what Wavescribe itself holds a receiver for; `held_elsewhere` (on each
receiver, and on each of those dongles) says when another program holds it: `{pid, program,
other_wavescribe, reason}`, else null. `busy_code` says it in one word for the page, the first
that applies: `scan`, `live` (the hand tuner), `watch` (a running watch, even beside stations),
`station`, `monitor` (the antenna test's spectrum monitor), `other_program` (`held_elsewhere`),
else null. Every view of a receiver (these, `GET /api/manage/receivers` and the hand tuner's
`/api/manage/live/<id>`, where the hand tuner may have moved it) gives `span_mhz` as `[lo, hi]`
in MHz: what it takes in, its centre ± half its sample rate (`span_mhz()`); a channel is heard
a margin inside those edges (120 kHz for broadcast FM, 60 kHz for a narrow channel). In the
receivers' views (these and `GET /api/manage/receivers`) `span_mhz` is where the dongle is
now (`now_center_hz()`: a loan to Hear it or a look, a walk's window, else where its dongle is
open, else its saved place), and `saved_span_mhz` is what it takes in at its saved place
(`center_mhz`): the page draws and judges each receiver by the first. Each
receiver keeps its full `serial`, so Settings can match a stick to its letter;
the scan job (`scan`) names its receiver by `device` and its dongle by the serial's last
characters only (`masked_serial`: `"…042"`), since a job's words get pasted into reports; the
saved scans and `last_scan` keep the full serial. The job's `started` is when it began (Unix
seconds). `country` is the ISO 3166 code of the chosen region where that region is one country's
band plan (`jp` → `"JP"`), else null: the CEPT countries and ITU Regions 1 to 3 are many
countries, and a region left to the computer's setting is not one chosen. It comes from macOS's USB registry (`radio/holders.py`:
`ioreg -r -c IOUSBHostDevice -l`, read at most every 3 s, nothing opened): a `UsbExclusiveOwner`
of `pid N, name` on the dongle or one of its interfaces, or an interface user client's
`IOUserClientCreator`. Device user clients alone don't count (browsers make one for every USB
device they list). A holder this process started is one of its own rtl tools, told by its pid
(`holders.own` notes each `rtl_sdr` and `rtl_power` as it starts, until it is reaped), without
`ps`, which a sandboxed process may not run; any other holder whose parent's command line names
wavescribe is another Wavescribe (`ps`), and the rest, or one `ps` can't answer for, another
program. `lsof` can't see it: libusb
on macOS goes through IOKit, not a file. Elsewhere than macOS it is always null. Every 15 s, a page FM station still named after its frequency takes its RDS name
(`adopt_rds_names()`). `tune` makes a page
station from a frequency and starts it, in one call: mode from the band plan, the class's
acknowledgement, a name from the catalogue or the band. The receiver stays where it is if it
hears the frequency there; otherwise `_centre_for` picks a centre that hears the new station and
every station the receiver has (where the hand tuner has it, else 250 or 300 kHz below the
frequency, away from DC, else the nearest kHz that keeps them all). With no such centre nothing
changes and the answer is a 400 with code `retune` (`retune_question`: `unfit`, `holders`,
`center_mhz`); `retune: true` goes ahead, and `/api/manage/receivers/<id>` asks the same before a
hand-set centre leaves stations out. `POST /api/manage/stations` moves the receiver the same way
for a radio station or watch it doesn't hear where it is tuned (`add_station`, with the same
planner: `_centre_for_station` tries, for a watch, where a watch is tuned (`plan_centre`) and
then every kHz from which it hears the whole window): without asking when that leaves nothing
out, else the same question with nothing changed, until the same body comes with `retune: true`.
After such a move its answer adds `receiver`, `unfit`, `live_closed`, `waiting` (as the move's:
`Keeper.left_waiting`) and `start_error`, as `tune`'s does. `POST /api/manage/stations/<id>/start`
does the same for a station already made that its receiver doesn't hear
(`RadioService.start_station`, the same `_centre_for_station`
and `_place`): it moves the receiver and starts the station, or asks the same question (code
`retune`) with nothing changed until the body has `retune: true`; where no centre hears the
station at all, the refusal has code `out_of_reach`. Its answer is `{"ok": true}`, and after a
move also `receiver`, `unfit`, `live_closed`, `waiting` and `start_error`. A receiver tuned by
hand is let go first, and what it paused starts again where it is still heard. A start never
answers a bare ok while nothing runs (`RadioService._still_waits`): a radio station that waits
adds `running: false`, `waiting` and `waiting_why`, and one whose receiver a scan, a check or
`SET_ASIDE` holds is switched off again and refused with `Keeper.words` (code `held` with
`holder`, or `set_aside`). Adding always saves: a station on `any` that no receiver hears is
added with `App.add_station(reach=False)` and waits, its `out_of_reach` the one waiting line
(`config._unheard_anywhere`, naming the page's **Move Receiver X there**); `receiver` in the
answers of add and tune is the receiver writing it, or null while it waits.

**Codes beside refusals** (`refusal.py`). A refusal the page may act on carries a `code` beside
its sentence, in the 400's JSON, so the page needn't judge from the words (which stay as they
are). `Refusal` is the base of `ConfigError`, `ChangeError`, `RadioError` and `WatchError`;
where a refusal travels as its sentence alone (the page's config errors, `effective_config`),
`said()` keeps the code beside the words and `Refusal.of()` raises it again. Every page route
answers a refusal with its code (`api.dispatch` for any `Refusal`, 409 for `terms` and
`unconfirmed`; `/api/stations/<id>/start|stop` too), so a sentence that gives the Terminal's
advice is never all the page gets. Besides the
questions (`acknowledge` with `privacy`, `busy` with `holders`, `scanning`, `language`,
`retune`) and `refused` (a mode `/radio/tune` refuses), a radio station, a watch or a tune is
refused with: `bad_frequency` (not a frequency in MHz, or none given), `out_of_band` (a
frequency no receiver tunes, or one this receiver can't be tuned to hear), `bad_mode`,
`bad_channel` and `bad_squelch` (`channel_khz`, `squelch_db`), `no_receiver`, `out_of_reach` (a
change that would tune a station where its receiver doesn't hear it, or a start of one that no
centre of its receiver hears; never an add, which saves and waits), and for a watch
`unknown_band`, `bad_window` (not two frequencies, or the start not below the stop),
`no_channels` (none on the band's raster in the range), `bad_threshold`, and `too_wide` with
`slice_mhz: [start, stop]`, the slice that fits that the sentence offers. A station in language
`auto` given a speech model that can't tell languages apart is refused with `cannot_detect`;
`GET /api/manage/models` marks each model that can (`detects_languages`: an ASR model on disk
that passes the test `plan_detecting` makes, so false for one not downloaded yet), for the
station editor to offer, and each that does or will once downloaded (`tells_languages`: that
test on disk, before it a Whisper run by mlx-audio that knows more than one language,
`asr/language.may_detect`). `recommended.auto`, for stations in language `auto`, lists those
that also know each language such a station may be, in the chain's order.

**Stations a receiver doesn't hear.** Whether a receiver hears a station is one rule for every
kind (`config.heard_by`): one of its frequencies inside the window and, for a narrow channel,
clear of the centre's spike; every channel of a watch inside the window. A station that fails it
is built anyway, with `Station.out_of_reach` saying why and where to centre the receiver, and the
app lists it unavailable with that reason and never starts it there (`open_source` refuses it
too). It is not a config error: a stations file with one starts,
and `doctor` warns `out of reach` instead of counting a page change not applied. Switched-off
stations, and those already out of reach, never hold a retune back. A page change that would
tune a station where its receiver doesn't hear it is refused with the same reason (code
`out_of_reach`); a station added or started from the page moves the receiver instead, as above.

**Tuners and antennas** (`radio/bandplan.py` `TUNERS`, `sources/sdr.py`, `radio/antennas.py`).
A receiver's tuner is read from the "Found … tuner" line librtlsdr prints on an rtl tool's
stderr (`sdr.note_tuner`, `tuner_said`): `rtl_sdr`'s (`_drain_stderr`), `rtl_power`'s as a scan
or a look sweeps (`scan._run`'s stderr reader) and the RDS `rtl_sdr`'s at its end
(`scan.name_fm`), at the first run that opens the dongle, and kept by serial in memory
(`sdr._tuners`); nothing is opened to ask. `tuner_for(serial)` is that tuner's `Tuner`
(its ranges, lowest first, and its gain steps above 0 dB), or None while it isn't known: not
opened yet, or a tuner `TUNERS` doesn't list, which is then taken as an R820T
(`bandplan.R82XX`; `TUNER_RANGE_HZ` is its range). `dsp.check_tunable(hz, tuner, who)` refuses
what a known tuner doesn't tune with the tuner's name and ranges, a gap included, and keeps the
words of before for an R82xx or a tuner not known; the receiver's own tuner is passed where a receiver is tuned (a tune,
the hand tuner, a scan's range and its "all", a move, and the planner's centres in
`_candidates`). `Keeper.receivers` gives each `writer.Receiver` its tuner's ranges as `tunes`
(an R820T's until the dongle has said), so a move clamps into them (`writer.within`: the nearer
edge of a gap) and the keeper's placements (`cover.feasible`, for a take-over and a free
receiver sent out) never put a centre in an E4000's gap. The stations file and the page add
antennas (`[[antenna]]`: `id`, `name`, `kind`, `size_cm`, `place`, `chargers_near`, `filtered`,
`range_mhz`, `coated_glass`) and link receivers to them (`[radio.receiver.<id>] antenna`);
`antennas.setup` lays the page's over the file's, by antenna id and by receiver.
`antennas.toml` is the one catalogue: the kinds (what decides their tuning: an `element` tuned
by its length, or fixed `tuned` and `near` ranges, a printed range, a filter), their group, and
each band's class of signal (`[[signal]]`). `radio/reach.py` is the model, pure and with its
sources in comments: an element's mismatch loss from the thin-wire induced-EMF impedance into
50 ohms, what that loss costs against outside noise (ITU-R P.372) and a 6 dB receiver, a
building's loss by place (ITU-R P.2109, Report P.2346, P.2040), and each band's level
(`likely`, `possible`, `unlikely`) from the margin its class leaves, with a coarse table where
no number can be given and the line that names what holds the band back; an element whose
length isn't said is judged at every usual length of its kind (`Shape.lengths`: from
`sold_from_cm` for a magnetic whip, else from its shortest), likely only at the worst of them. The catalogue is its
own route, `GET /api/manage/radio/antenna_kinds` (`admin.antenna_catalogue`,
`antennas.catalogue`, cached per region with a `version` from a hash of its contents): the kinds
with `reach` at the usual length and `set_cm` (`Kind.set_cm`: per band, the quarter wave at its
middle to set an element to, where the kind has that length), the groups, and the lines said
alike. `GET /api/manage/radio`
keeps the kinds' legacy fields (`Kind.legacy_view`, `group` as the group's name) and names the
catalogue's `antenna_catalogue` version; it gives `antennas` (each with the receivers it feeds,
`origin`, `file` or `page`, `size_known`, `tuned_mhz`, `reach` and `texts`) and, per receiver,
`antenna`, `place`, `tuner`, `tuner_checked`, `tunes_mhz`, `gains_db`, `reach`, `tuned_mhz` and
`texts` within its tuner's ranges, and `reach_mhz`, the tuner's ranges cut by the antenna's
(`antennas.reach`); `reach` follows the region of the radio view. `GET
/api/manage/radio/antenna_reach` (`admin.antenna_reach`, `antennas.preview`) gives the same for
an antenna not saved. Both new routes have v1 counterparts at read scope. Everything a page
needs to draw antennas comes from the server. An antenna informs and never forbids; linking one
(`admin.link_antenna`) writes the settings and nothing else, no reload or reconcile.
`cover.cover` takes the antennas' ranges by receiver (`Setup.ranges`) and puts a window on the
free receiver whose antenna fits it best, saying of one placed on a receiver with none
(`no_antenna`) or the wrong one (`antenna_unsuited`, with `better`) why.

**Kept stations and the receiver that writes them** (`radio/keeper.py`, `radio/writer.py`). A
radio station's `device` is a receiver's id, which pins it there (`Station.pinned`), or `"any"`
(also a station with a frequency and no other source, when there are receivers); `pin = true`
pins an `any` station to whichever receiver writes it. `Station.sdr.device` is the receiver it
is on now: `build_station` puts it on `prefer` when that one hears it, else the named one, else
the first that hears it. A station switched on is *kept* (`Keeper.on`, saved as `run.stations`)
until it is stopped; nothing else takes it out. `Keeper.bind` asks `writer.assign` who writes
each kept station (the pinned receiver first, then the one writing it now while it still holds
it, `Keeper.writing`, then the one at its place longest, `Keeper.since`) or why it waits
(`Keeper.waiting`, `writer.REASONS`; a receiver a scan has, or the hand tuner tuned outside the
window or to another gain, `LiveService.holds`, is `held`: the stations would reopen the dongle
at their receiver's gain, undoing the one chosen by hand), and rebuilds the config with those receivers as
`effective_config`'s `bound`. `Keeper.reconcile` then makes what runs match: it stops what waits (kept still),
re-points a running channel whose dongle moves (`Pipeline.repoint` → `SdrChannelSource.repoint`,
then `RtlSdrDevice.move`: the station's run, voice detection and queue go on), restarts one that
changes receiver or can't be re-pointed (a band watch), and starts what is newly written. It
leaves alone every station on a receiver a scan or the hand tuner has, and while paused it only
notes in `App._held` what resume should start. It runs at the start (instead of starting the
saved list blindly), after every `_reload` (a page change, a receiver's settings), when a
station is started, and whenever a scan ends or the hand tuner closes, paused anything or not
(`RadioService._resume`). `App._reload` changes a running radio station in place and leaves
where it is heard to the keeper.

Reconcile decides and stops under `App._lock`, lets go of it while the sources it stopped end
(`join_sources`, up to 10 s), then takes it again (`Keeper._start`) and starts only what is
still to start: kept (`Keeper.on`), still written by that receiver, the receiver neither held
nor claimed, not paused meanwhile (else it notes it for resume), not running already; once the
keeper is closed it starts nothing. Its callers call it outside the lock (`_reload` after its
own locked part, `_apply_settings`; a push, `App.ingest`, after its batch's;
`admin.move_receiver` after deciding), so a Stop or a Pause clicked during a move answers at
once. What may run changes under `App._lock`, and the wait for an old source to let go is made
outside it (`join_sources`). `App.start_station` and `App.stop_station` take it to put a
station in `Keeper.on` and `listen_only_run` or take it out, with the run list in ui.toml, so
that of a start and a stop at once the later wins in all of them; `App._apply_settings`, to
lay the settings over the stations again and narrow `Keeper.on` to those there are;
`App.start_after_old_sources_end` and `Keeper._start`, to start what is still to start once
the wait is over; `App.pause`, to set `paused_since`; and `Keeper.claim`, which a scan
(`RadioService.start_scan`) and the hand tuner (`LiveService.tune`, only when it moves the
dongle, before its own lock) take before they look at what runs on the receiver and stop it. A
stream started again (Start just after Stop, or a page change of its address) waits for its old
source outside the lock, as reconcile does, then starts only if it is still on
(`App.start_after_old_sources_end`); nothing starts once the keeper is closed or the pipeline
has stopped, not even after a wait. Claims are counted per receiver. A hand-tuner reopen
that fails gives back what it stopped once its claim ends; `App.close` closes the keeper first
and lets the hand tuner go without resuming anything. A station whose class wants a
confirmation the file doesn't give, on any receiver only because it names none, is built
switched off (`Station.unconfirmed`, the refusal's words) instead of failing the file; it is
written back naming no receiver, so it stays so, takes any change, and only being switched on
asks for the confirmation (400, code `acknowledge`).

A move is `admin.move_receiver` (`POST /api/manage/receivers/<id>/move`, the centre checked by
`dsp.frequency_hz` and against `Receiver.tunes`): `writer.move` gives what it stops and starts,
what another receiver writes instead (`handed`), and a free receiver that could take over
(`instead`, from `cover.window_for`), or the pinned stations it would stop (code `pinned` unless
`force`); the answer adds the starts that failed (`Keeper.failed`). A receiver a scan or the
hand tuner has (the tuner even inside the window) refuses a move with 409 and code `held`
(`api.dispatch` answers a `RadioError` with that code with 409; other refusals are unchanged). The
receiver's place before the person's last move of it is kept for Undo (`Keeper.last`: the
keeper's own moves neither set nor clear it; `/undo` moves back with `force`, and with none is
refused); the answer's `waiting` is `Keeper.left_waiting` (above). The
place takes effect in the settings at once and is written to `config/ui.toml` after `REST_S`
(2 s) at rest (`Settings.update(save=False)`, `Settings.save`). `admin.update_device` (the
settings form, and `RadioService` when a new station needs the receiver elsewhere) still asks
`retune_question` before leaving stations out, then saves and reloads, and the keeper does the
rest: what it leaves out is stopped and kept, never dropped from `run.stations`.

**Listening by hand** (`radio/live.py`, `/api/manage/live/<receiver>`, the hand tuner; the page
plays a frequency through the ear above, which uses its `LiveReceiver` and scanner). A
`LiveReceiver` is one more consumer of the dongle's shared `rtl_sdr` pipe, like a station's
channel, but nothing is segmented, transcribed or stored: its audio goes to the page's audio tap
as `live.<receiver>` (station ids can't contain a dot). Retuning assigns `tuning`; the
next block rebuilds the demodulator, so moving within what the dongle hears is instant and the
pipe never restarts. While a client polls (every 250 ms) or a scan runs, each block also gives a
spectrum: an 8192-point FFT averaged over 8 segments (about 293 Hz per bin at 2.4 MS/s), reduced
by maximum to at most 1024 bins for the requested span. The **scanner** works on that spectrum
rather than retuning channel by channel: every block it measures each listed channel's power over
the median noise, holds the strongest one above the threshold, and moves on `hold_s` after it
goes quiet; lockouts skip channels, and the receiver's learnt spurs are locked out from the
start. A frequency outside what the dongle hears, or another gain, needs the dongle to itself: it
reopens at a transient centre 300 kHz (WFM) or 250 kHz (otherwise) away from the frequency, off
the DC spike, and the receiver's settings are not touched. Stations on that dongle are paused
only when the request sends `pause: true`, and start again when listening ends; a background scan
takes the dongle back the same way. The privacy classes apply as for stations: utility and
private need the kind's `listen`, and an acknowledgement given here confirms it for the kind. A receiver nobody polls or listens to
closes after 60 s. **Add as a station** turns what is tuned into a page station (`radio.tune`, as above),
listen-only or transcribed, with the name, language, `languages` (those language `auto` may
be) and translation languages it is given, as a tune takes them. A tune may still say which view
it comes from (`from`: `find` or `listen`); a station refused because the receiver is tuned by
hand says to let it go on Radio first.

**Watches** (experimental; `dsp/activity.py`, `sources/watch.py`, `radio/watch.py`; not the station
alerts' `StationWatch`, below). A station whose `SdrTuning` carries a `Watch` (the channels of one
window) gets a `WatchSource` instead of a channel: one more consumer of the shared pipe. On the
dongle's thread, each block goes to an
`IqHistory` (the last 2 s as the dongle's 8-bit samples, about 10 MB) and an `ActivityDetector`:
4096-point FFTs averaged into frames (29 of them, 49.5 ms, at 2.4 MS/s), each channel's power over
the middle 80 % of its width against a noise floor kept per bin, which follows the bin only while
its channel is quiet (down in about 2 s, up in about 20 s). The centre's bins (±1.5 kHz) are left
out, and so are a learnt spur's, as far again as half the bin it was learnt at (a list without
`bin_hz` isn't used). Two frames 8 dB over the floor start a transmission; 1.2 s under it less 3 dB end it;
under 0.3 s it is counted, not kept; after 120 s it ends with reason `carrier` and its bins' floors
jump to its level. A start 20 dB under a busy channel within three channels, or under its own mirror
about the centre (a receiver shows a weaker mirror of strong signals), is suppressed. While half the
channels (at least four) rise at once, and for 0.5 s after, nothing starts and the floors hold;
after 10 s of that without a break the floors are learnt afresh from the median of the next 0.5 s,
as at the start. Unless one channel stands 15 dB (`OVERLOAD_DB`) over every channel beyond its own
reach (three channels either side, those overlapping it, and those about its mirror and about the
third-order copy its I/Q clipping makes at −3 times its offset, folded into the band): that is
`overload`, a transmitter close by. That channel may start and nothing else does, the floors hold,
and once it has started the time doesn't count towards learning them afresh. The same holds while
1 % or more of a frame's 8-bit samples are at the converter's limits (`CLIPPING`; counted per FFT,
so the frames before a key-up in the same block don't clip) with a channel on top and no rise: the
copies then land on a few channels of their own. A catch busy during an
overload has `reason` `overload`, which wins over `carrier` and `stopped`. The margin is measured on
synthetic IQ: a walkie-talkie overloading the receiver stands 26 to 48 dB over the rest where the
converter clips (17.5 dB at worst without clipping); white, sloped and comb noise, USB clicks and a
carrier clipping from outside the window never more than 12 dB in a frame. A transmitter close by on
none of the channels leaves only its products on them, and one of those can stand over the rest. So
in every frame overloaded in that sense (the window risen, or clipping), the frame's FFT is searched
for the strongest signal in the whole window (`_strongest`): the power over 8 dB (the busy
threshold) above each bin's floor (so the dongle's spike at the centre, always there, and a signal
learnt into the floor are no signal) summed over a channel's width about each bin, its frequency the
power-weighted middle of the strongest such window. When that is more than a
quarter of a channel's width from every channel, stands 6 dB (`OFF_CHANNEL_DB`) over every other
signal in the window beyond its reach (its splatter, its mirror and its third-order copy: one
transmitter, not a comb of lines), and, with no channel on top beyond that reach, 15 dB over every
channel beyond it, nothing starts. Two such frames in a row make it the overload's transmitter, off
the channels, named to the kHz, or not named within 60 kHz of the window's edges, where signals from
beyond fold in. The converter clipping with no channel on top is an overload too, not
interference: when the strongest signal isn't on a channel, or isn't clear of the
rest, it is an overload off the channels with no frequency (a transmitter beyond the window, where
it isn't seen, clips the converter all the same); when it is on a channel but stands over nothing
(two transmitters close by at once), it is an overload with neither (`on_channel` null), and that
channel may still start if it comes to stand over the rest. A window rising without clipping and
with no channel on top stays `interference`. An overload nothing is caught from (off the channels,
or with neither) is learnt into the floors after 10 s without a break, as interference is, so a
transmitter that stays doesn't leave the watch deaf; learnt while the converter clips, the overload
stays noted (`overloaded_at`, so the status's `overload`) until it has stopped clipping for 0.5 s,
and starts nothing new as off the channels meanwhile.
Measured on synthetic IQ at 2.4 MS/s: such a transmitter stands 10 to 14 dB over every other signal
with a product 10 dB under it on a channel, and 25 to 33 dB without; the same noise, slopes, combs,
USB clicks and carrier clipping from outside the window never more than 2 dB (those that clip are
overloads off the channels with no frequency, by the rule above); on-channel overloads, with the
radio up to 3 kHz off its channel, never a frame off the channels. It costs 30 to 60 µs per
overloaded frame (20 a second), a few per cent of the detector, and nothing otherwise; counting the
clipping per FFT costs nothing while the converter doesn't clip (16 ms per second of IQ for 16
channels, with it and without). One overload is one transmitter: its channel
(when it starts) or its frequency off the channels (when sure) is fixed until the overload is over,
no other channel starts in it, and `deaf_reason` stays `overload` from then on, though a frame may
have no channel on top. Deafness of 3 s or more, and an overload off the channels at once (no catch
says it), is logged once (`watch_deaf` with `reason`, `overload` or `interference`, the `clipped`
share, and for an overload `on_channel` and its `mhz` where the class keeps text; `watch_hearing`
with the same `reason`), shown as the station's `warning` (a sentence) and `deaf` (the reason) in
the status, and published as a `Hearing` (with `reason`, and `off_channels`, the sentence saying
where it was) each way, which `radio watch` prints; for an overload it prints what to do, with
`--gain`, and an overloaded catch too short to make the watch deaf prints it with the catch. The
status also carries `overload` (see `status()`, above). Listening by hand (`radio/live.py`) gives the same `overload` object in
its view while the dongle's converter clips 1% or more of the samples, and for 10 minutes after,
with `freq_hz` and `on_channel` null: it doesn't tell which signal on the window clipped it. A start opens a `NarrowbandDemodulator` for its channel fed
from the history 0.3 s before the first frame above the floor (but never before the previous catch's
audio on that channel ended), at most four at once (`watch_missed` otherwise); an end gives a
`Catch` with the audio up to 0.3 s after. The dongle's thread queues catches for the station's (16
at most; beyond that `watch_behind` counts them, so that thread never writes to the store), and when
the watch stops, what is still being caught is cut where the IQ ends and published. For a class that
keeps no text, those log lines carry counts, not frequencies. The source's iterator hands catches to
the pipeline one at a time: quarter-second chunks with the catch's `freq_hz`, a discontinuity on the
first so the VAD starts afresh, and 0.8 s of silence after so its last utterance ends there.
`freq_hz` goes from chunk to utterance to `segments.freq_hz`. The pipeline tells the source which
chunks went through the VAD (`checked(chunk)`) and which utterances passed the gate (`speech(utt)`),
so once the catch's audio has been read it is published (`watch.publish`) with `voice` true, false,
or null where nothing looked for speech in it (a watch only listened to); the store and the command
line subscribe. In the ASR worker, language `auto` runs `transcribe_any` (`asr/language.py`) with a
model whose wrapper says it can tell languages (`MlxAudioTranscriber.tells_languages`: a
multilingual Whisper, by its config): Whisper's language probabilities (`identify_language`, as the
re-check has them), narrowed to the station's `languages` unless those together are under 10 %, then
the station is replaced by one in that language for the checks, translation, alerts and the store.
`plan_centre` puts a window narrower than about 0.9 MHz wholly above the centre (lowest channel −
250 kHz), so its mirror falls outside; a wider one is centred between two channels, and a window is
planned as it will be tuned, so a slice suggested for a band too wide fits after centring. That
slice is the longest run of the band's own class of channels, with none of another between them,
that fits (nearest the middle among equals), and the refusal names the parts of another class
(`other_kinds`). The class
of a watch is its strictest channel's, each channel's being the strictest its edges reach at the
watch's channel width, under whatever region is chosen (`SdrTuning.policed`).

### Alerts

```
transcript (source language) ─► RuleSet.evaluate ─► hits ─► Alerter ─► alert (stored)
                                                              │
                         translation queue, priority 0 ◄──────┤  wait ≤ translation_wait_s
                                                              ▼
                              language check ─► notify / speak:<lang> / log ─► delivery state
```

- **Keyword rules** (`rules/`) run on the source text the moment ASR finishes, on the ASR thread.
  Topics live in per-language packs (`config/keywords/<lang>.toml`, or `keywords/` beside an
  alerts file kept elsewhere, looked for first); a rule names topics, so one
  rule serves every language that has a pack, and only those, plus the languages of its own
  `terms`. `GET /api/manage/rules` says so for each rule (`languages`: primary subtags, null
  for a pattern or a rule in words, which match in any language; `RuleSet.languages`) and
  names the running stations written down whose language no keyword rule that is on has words
  for there (`uncovered`: `[{language, stations}]`, a station in language `auto` counted with
  each language it is narrowed to; `RuleSet.uncovered`). Matching (`rules/text.py`) folds case, and accents
  where they are optional (Latin, Greek, Cyrillic, Hebrew and Arabic points; a Thai tone mark,
  a Devanagari vowel sign or a Japanese voicing mark stays part of its word), stems with Snowball when it has the language (pack terms are base forms; plurals match), keeps
  word boundaries ("REN" never matches inside "renda"), matches terms in capitals exactly
  (acronyms), and falls back to substrings for scripts without spaces. A term starting with `=`
  matches as written, without stemming, for words whose stem a common word shares (Snowball
  stems *tornado* like *torna*, "becomes"). Words a term joins with a hyphen match only joined
  so in the text, or written as one word: apart they can be other words (a company called
  "E-Redes" against *e redes*, "and networks"; three of 41 low alerts on held-out stations).
  `near = ["local"]` raises a rule's severity one level
  when a place from the pack is named in the same utterance. Text the ASR checks flagged as
  another language never rises above `low`. The `repetition` flag
  doesn't cap severity. A flagged line Whisper is about to re-check (`Result.rechecking`) is
  read by the keyword and LLM rules once, when the verdict is in (`Pipeline(on_rechecked=…)`):
  replaced by Whisper's text in the station's language, it can raise an alert at full
  severity; kept, it stays capped at `low`. Rules never read both versions, so a re-checked
  line can't raise two alerts or count twice towards `min_mentions`, and nothing is lost by
  waiting: until then it could only have raised a `low` alert, which is never announced.
- **Regular expressions:** a keyword rule can have `regex = [...]` beside its topics and terms,
  matched on the source text ignoring case and nothing else (no folding, no stemming), in any
  language; `stations` narrows them down. A match is marked and highlighted like a term, and the
  hit's `terms` holds what was said. Python's `re` has no timeout, so the cost is bounded
  instead: patterns are compiled when the rules load and refused, with the rule's id, when
  invalid, longer than 200 characters, more than 20 in a rule, matching empty text, or repeating
  a group that itself repeats (`(a+)+`, `(\w+\s?)*`; found on the parsed pattern, and an atomic
  group or possessive repeat is allowed). Each reads one utterance, at most 2,000 characters,
  and a pattern that takes over 50 ms of CPU on one is named in the log. The cost is this
  thread's CPU time (`time.thread_time()`), not the clock: on a loaded machine the clock also
  counts the wait for a CPU. Overlapping alternatives inside a repeat (`(a|ab)+`) are not detected.
- **Station alerts** (`kind = "silence"` or `"traffic"`, `alerts/watch.py`): no second monitor. Every 5 s
  `StationWatch` reads `Pipeline.status()`, the snapshot the page shows, and a running, transcribed
  station is silent while its source is down or reconnecting, has sent nothing for 15 s, or its
  audio level (the RMS of the latest chunk) is below `level_db` (default −50 dBFS) at every
  reading. After `after_minutes` (default 5) it raises one alert through the Alerter
  (`on_station`): cooldown, actions, CAP, webhooks and store as usual. A station that goes
  silent while the rule's alert is open (and within the cooldown) joins it unannounced, so a
  network outage that silences every stream is one alert. Once a station has had audio for
  10 s it is back; when every station in the alert is, `station_back` says so once ("Audio is
  back on … after 12 minutes", the alert's `reason`) through notify, log and webhooks, never
  spoken, and the alert closes, so the next silence is a new alert. Listen-only, switched-off
  and stopped stations never alert (a station stopped while silent ends its alert quietly), the
  `StationWatch` waits while the models load (sources aren't read then), and a narrowband channel
  or a watch is silent between calls by design, so only its outages count. The alert's text is
  Wavescribe's own, in English like the page, with no words heard: delivery translates it for
  `notify_language` and each `speak:<lang>` like a quote, and speaks it without the voice's
  `intro`. With no station rules the status isn't read at all.
- **Traffic announcements** (`kind = "traffic"`, opt-in): an FM station's RDS turning on TA with
  TP (TA alone means it relays another station's announcement, by EON), as `dsp/rds.py` decodes
  it into the station's health (`SourceHealth.rds`, in `Pipeline.status`) after seeing the flag
  twice in a row. Only the change from off to on alerts ("Traffic announcement on …"), also on
  a listen-only station, since RDS needs no model; announcements within the cooldown fold into
  the rule's open alert, unannounced. `stations` limits it to some stations.
- **Confirmation:** a rule with `min_mentions = N` holds its alert at `low` (stored, not
  announced) until N mentions within the cooldown, or one that names a `near` place. Mentions
  heard as another language don't count. Reaching N raises the alert, which is then announced
  through the usual "severity rose" path.
- **Grouping: one alert per incident.** Repeats of a rule (on any station) fold into its open
  alert as mentions and are not announced again, unless the severity rises. Once nobody has
  mentioned it for `cooldown_minutes` (default 15, sliding) the incident is over and the next
  mention is a new alert, with one exception: a line a station says again within `REPEAT_S`
  (24 h; a programme broadcast again, cut differently by the speech model: at least
  `REPEAT_OVERLAP` of the shorter line's words of three letters or more, and 8 of them) folds
  into the alert it raised then, as a mention, while that alert stayed low; an announced one is
  announced again as before (`Alerter._repeat_of`; on held-out stations 6 of 38 low alerts were
  such repeats, 4 to 8 h apart). While it goes on, a mention `remind_minutes` (default 60; 0 for never)
  after the last announcement brings one "still being mentioned" reminder ("STILL HIGH · water
  · …", "Mentioned 25 times since 09:40: …" with the translation already made): notification,
  log and webhooks, never spoken, and the alert's delivery state is left as it was. One
  utterance that trips several rules is announced once, by its most severe alert; the others are
  marked `covered` (the page shows them as "+ water, hazards" on the lead card). This also holds
  when an alert escalates while its previous delivery is still in flight, and for reminders. An
  escalation that comes just as a delivery has recorded its outcome is announced once, by
  itself: the finishing delivery sees the alert pending again and leaves it alone.
  Every alert event handed on (the page, `/feed/v1/events`, webhooks, the agent tools) carries
  `change`: `new` (its first announcement), `escalated` (announced again, more serious),
  `reminder`, `ended` (a station alert is over), or `update` (a mention folded in, a
  translation, a delivery outcome: nothing announced). Webhooks only ever get the first four;
  CAP sends the last three as an `Update` with its own identifier in the alert's `incidents`.
- **Robustness:** alerts are delivered even when the database can't be written. A delivery that
  couldn't run at all (its queue full, an error) shows as `failed`, and the rule's next mention
  announces it. One whose actions ran but reached nobody (every notify and speak failed: a
  notification that times out, a voice that isn't installed) is tried again at a mention 5
  minutes later, then 10, 20, 40 and 60, as `change: update`, without sending its webhooks
  again.
- **Delivery:** the severity's actions come from `[actions]` in `config/alerts.toml`. Translations
  for the notification language and each `speak:<lang>` are requested ahead of the station
  backlog (`Pipeline.request_translation`, queue priority 0), and delivery waits at most
  `translation_wait_s` (default 10 s), then goes out with what it has. Each translation must pass
  the language check (py3langid) or it's discarded; models list targets they were measured
  inventing content for in `unsafe_targets` (MADLAD: `uk`), and those are never requested. A
  spoken alert says `intro` plus the checked translation (or the words as said, when they are in
  the voice's language), or the language's fixed `fallback` phrase, so nothing unchecked is
  spoken and a voice always has words to say. The voice must be installed
  (`say -v Unknown` silently uses the default voice, which would read one language as
  another): with a voice that isn't, that `speak` action fails, nothing is spoken in that
  language, and the alert shows as partly delivered, or as failed when nothing else reached
  anyone (a warning at start, `alerts test` and `doctor` name the missing voice).
  Actions run one at a time on one thread, so speech never overlaps. Once an alert is above
  low, its quote is also translated into its stations' `alert_languages` (`stations.toml`),
  asked for after the delivery's own translations and never waited for, so the page, CAP and
  webhooks carry it in those languages whoever is notified in them.
- **Delivery state:** `pending`, then `delivered`, `partial`, `failed`,
  `logged` (log only), `covered` or `muted`. `delivered_at` is set only when an action that reaches a
  person confirmed it, and each action's outcome is stored (`actions`).
- **Muting a rule** (`alerts/mute.py`): `POST /api/manage/rules/<id>/mute` with
  `{"for": "hour" | "tomorrow" | "until_unmuted"}`, or `{"for": null}` to switch it back on
  (the key is required). "tomorrow" ends at the next 07:00 on the Mac's clock. While a rule is
  muted its hits still make and fold into alerts, stored and shown with status `muted` and
  the severity they would have had; nothing is translated for them, no action runs (no
  notification, sound, voice or log line of `alert`) and no webhook, push or mesh message
  goes out; the alert covers no other alert of the same sentence, and reminders and a
  station's "back" message are held too (`alert_muted` in the log). Nothing counts as tried or
  announced, so a mention after the mute ends announces the alert at once. A mute is kept in
  `config/ui.toml` (`[alerts.muted]`: rule id = the second it ends, or `true`), so a restart
  doesn't end it; one that has ended is no longer read and leaves the file at the next change,
  and deleting a page rule removes its mute. `GET /api/manage/rules` gives each rule `muted`
  (bool) and `muted_until` (epoch seconds, null while not muted or muted until switched back
  on); the page may send both back with a rule. The live feed carries a muted alert with its
  status, as it does a `logged` one.
- **CAP 1.2:** `wavescribe alerts cap <id>` and `GET /api/alerts/<id>.cap` render an alert as a
  CAP document: one `<info>` in the source language with the quote, and one per checked
  translation, marked `machine_translation`. Certainty and urgency are always `Unknown`: a keyword
  on the radio says nothing about either. Severity maps critical/high/medium/low to
  Extreme/Severe/Moderate/Minor. A station alert's category is `Infra` (silence) or
  `Transport` (traffic), and its note says it was seen on the station's status, not in what was
  said. Every alert's scope is `Restricted` with a `<restriction>` saying it was made by machine
  for the system it was sent to and is not an official warning (a test's says it is a test);
  the note ends "Not an official warning.", `senderName` is "Wavescribe (machine
  transcription): " and the stations, and the status stays `Actual` (`Test` for a test).
- **Views:** the page has an alert feed (recent alerts above `low`, in the viewer's language when
  a checked translation exists; tap to open the station, ▶ to replay) and highlights the words
  that matched in the original text, or underlines the utterance when a translation is shown.
  `wavescribe alerts` lists alerts; `wavescribe alerts check "<text>" --language pt-PT` shows what
  a sentence would trigger (with the rules `serve` runs: alerts.toml plus the page's changes, as
  for `listen`, `test` and `replay`; `--settings` points `check`, `test` and `replay` at the page
  settings `serve --settings` uses); `wavescribe alerts test` sends a notification and speaks each voice;
  `wavescribe alerts replay --alerts <draft.toml>` runs every stored transcript through a draft
  rule file with the real `Alerter` (cooldown, folding, confirmation, one announcement per
  sentence), a clock that follows the recordings, and actions that do nothing. It prints what
  would have been announced, so rules are tuned on what the stations actually say. It sees only
  what was stored: a loop the ASR checks dropped reached the rules live but was never written
  down, so its low alert (never announced) isn't replayed, and where it folded into an open
  alert live, that alert's cooldown ran longer live than in the replay, which can then announce
  a later mention that live folded in.

## Data model (SQLite)

`data/wavescribe.db` (`store.py`):

- `stations(id, name, language)`
- `segments(id, station_id, t_start, t_end, kind DEFAULT 'speech', audio_path NULL, audio_bytes)`
- `transcripts(segment_id, lang, text, model, confidence, latency_ms, flags)`; `flags` holds the ASR checks' verdicts, e.g. `lang:es`, `rechecked` once Whisper listened again (schema 2; schema 1 is migrated on open), `weak` for a broadcast FM line heard through hiss (`radio/weak.py`), and `untranslated:<target>:<why>` for each translation the reply check left out, or left out because the machine was too busy (`busy`), written with the line's translations (`Store.add_translations`); `translated:<target>:later` takes its place when the person had it translated afterwards (`Store.add_later_translations`). A re-check that replaced the text updates the row in place (`Store.update_transcript`: text, model, flags), and the FTS triggers follow
- `translations(id, segment_id, lang, text, model, latency_ms)`, unique per (segment, language)
- `transcripts_fts`, `translations_fts`: FTS5 external-content indexes kept in step by triggers

- `alerts(id, rule_id, severity, first_at, last_at, stations, language, quote, terms, mentions, segment_id, status, delivered_at, delivered_severity, actions)`: one per rule firing, repeats folded in; the quote keeps the source text after its transcript is pruned (schema 3)
- `alert_mentions(alert_id, segment_id, severity, terms, spans)`: each utterance's hit, with character spans for highlighting; deleted with the utterance
- `alert_summaries(alert_id, lang, text, model)`: checked translations of the quote, one row per language, so no language is hard-coded in the schema
- `alerts.spans` (JSON `[[start, end], …]`, code-point offsets of what matched in the quote: a keyword's, or the LLM's exact words) and `alerts.exact_words` (an LLM rule: 1 the spans are its exact words, 0 it gave none that are in the line; NULL for other rules, for older rows and for a quote that isn't the line), schema 14; both are emptied with the quote when a class's text is pruned. The page API returns them on each alert (`/api/alerts`, live alert events); the feed's alert event doesn't carry them, since its `text` may be a later mention
- `alerts.place`: where the LLM that made or checked the alert answered (`built_in`, `this_mac`, `own_computer`, `online`), kept as it was; NULL when no LLM had a part in it and in older rows, schema 17
- `alerts.kind` (`keyword` or `llm`) and `alerts.reason` (the LLM's one-line reason), schema 4. A station alert has kind `silence` or `traffic`, Wavescribe's own words as its quote (language `en`), no mentions rows, and "audio is back …" as its reason once it ended
- `deliveries(id, output_id, event, ref, t, ok, status, error, attempts, ms, delivery, after_restart)`: one row per output request, capped at 10,000 rows (schema 4); `delivery` is an alert's delivery id and `after_restart` says the alert had waited through a restart (schema 8). An alert given up as too old, or dropped from a full queue, is a row too, failed, with the reason
- `outbox(id, output_id, delivery_id, event, raised_at, attempts, next_at, privacy, first_at)`: one row per alert on its way to an output, until it is delivered, refused for good, older than the output's `alert_max_age_hours`, or its output is removed; at most 2,000 per output. `event` is the JSON as it is sent, `privacy` the classes of radio its words were heard on (NULL: no words), and `first_at` the alert's first mention, which `Store.prune_outbox()` counts a class's days from (schema 8)
- `segments.privacy` (the class the row was heard under), `alerts.privacy` (the classes of the alert's stations when heard, comma-separated), index `segments_class`, schema 6; at start, older rows take their station's current class if it isn't broadcast
- `catches(id, station_id, freq_hz, t_start, t_end, mode, band, label, snr_db, peak_db, voice, reason, privacy)`: one row per transmission a watch caught, kept and pruned like text of its class (not written at all where the class keeps no text); its words are the segments of the same station and frequency over the same moments, read with their translations under the same rules (`Store.catches`). `segments.freq_hz` (where radio was heard), schema 7
- `alerts.checked` (1 the LLM confirmed the match of a rule with `verify`, 0 the match was raised without its answer, NULL otherwise and in rows from before), schema 9
- `marks(id, freq_hz, kind, width_hz, privacy, band, first_seen, last_seen, first_snr_db, seen_looks, missed_looks, first_look, last_look, steady, ghost, last_active, dismissed, looks_like, name, let_go, ignored)`: the places the receivers' detectors saw something (radio/marks.py), schema 11; `ignored` (schema 16) a mark the person ignores, `let_go` (schema 12) marks a row that is only the place of a mark let go at `MARKS_MAX` (`Marks._gone`, at most `LET_GO_MAX`), its id, kind, frequency, width, class and first and last sighting. Written whole by radio/marking.py (`Store.save_marks`), only the classes that keep text and for as long as they keep it; never audio or words
- `digests(id, request_id, made_at, scheduled, kind, since, until, stations, names, language, outcome, text, notice, counts, details, heard_on, privacy)`: every summary made, asked for or on a schedule (`Digester.keep`, `Store.add_digest`), schema 13. The list's fields are columns; `details` is the rest of the answer as JSON (points, sources, alerts, unread, model, timings). `heard_on` names every station whose name or words it carries (its own and its alerts'), `privacy` the classes of the lines it read and of its alerts that carry words: another machine gets it only when `Exports.quotes` would give it those words, and `Store.prune_digests()` removes it once the start of its window is past the store's text retention or a class's `text_days`, as for the lines it was made from. The newest 200 are kept (`DIGESTS_KEPT`); ids are AUTOINCREMENT, never given twice
- `radio_events(id, kind, t_start, t_end, count, freq_hz, band, privacy, receiver, station_id, how, lo_hz, hi_hz, level)`: what happened on the radio over time (radio/history.py), schema 14: `writing` (a kept station on the air; `how` text or listen), `seen` (open radio; `how` wide, narrow or am), `said` (private radio: time and channel only), `overload` (`lo_hz`/`hi_hz` the window, `level` the worst clipped share) and a receiver's troubles (`privacy` NULL). One row per span: `History` extends a span in memory while events of its kind at its place come within its gap (`GAP_S`) and writes what changed every minute (`Store.save_history`), only for the classes that keep text; `Store.prune_history()` keeps each class as long as its text (`history.kept_days`: never past the store's own retention nor 30 days; all of a class that keeps none, at once), receiver rows by the store's own. Digital services are never recorded
- `achievements(id, reached_at)`: which of `radio/achievements.toml`'s firsts were reached and when, nothing else, schema 10. `radio/achievements.py` sets each once, only from broadcast and amateur radio heard here, where a line or its translations are stored (`Store.add_transcript`, `Store.add_translations`) and where Radio reads RDS names (`RadioService.adopt_rds_names`, a scan's names as they go into the catalogue); `GET /api/manage/radio/achievements` reads them, no route writes them, and no retention prunes them

The schema version lives in `PRAGMA user_version`, and `meta(key, value)` keeps `written_by`,
the version of Wavescribe that last opened the store. A test build of the Mac app carries its
own version, pyproject's with its commit (macos/README.md, **Version**), so its `written_by`
never passes for the release's. A store whose schema is newer than this build's is left
untouched and refused (`NewerData`; the command stops with exit code 5, which the Mac app shows
rather than starting the server again): the sentence names `written_by` as the version to use
(or "the newer Wavescribe that wrote it", for a store from before it was kept or one whose
`written_by` is this build's own number) and the other way forward, another data folder (in the
Mac app, which has one, installing that version), and names the copy for this build's schema
when one is beside it. An older store (schema above 0, below this build's) is copied before
anything in it changes, beside it as `wavescribe.schema-<N>.db`, N its schema (`_keep_copy`):
one consistent copy through SQLite's backup, with what the WAL holds, made a single file
(rollback journal), written under a passing name and then put in place, and logged
(`store_copied`, with its size and time). There is one per schema: a later upgrade from the
same schema replaces it, and nothing else removes it. Where it can't be made (less free space
than the store and its WAL, a folder that can't be written), the store isn't brought up to date
and is left as it was (`NotCopied` says so in plain words; `store_not_copied` in the log). The
store is then brought up to date in one transaction (`_upgrade`): every step from its version
to this build's, or none, so a step that
fails leaves the store as the build that used it before left it (`UpgradeFailed` says so), and
each step looks at the columns there are, so a store an interrupted step left behind still comes
up to date. New tables and indexes come first (`IF NOT EXISTS`), which the older build doesn't
read. `written_by` isn't noted on a full disk; the store opens all the same. A store file SQLite
can't read as a database is refused and left as it is (`StoreDamaged`). The database runs in WAL mode, so `wavescribe
search` can read while `listen` or `serve` writes. Searches read through a second, read-only
connection, so a `LIKE` scan never delays a write. A segment row is written as soon as ASR
finishes; its translations are added when they arrive. Empty transcripts (silence) are not stored.

**Search** uses FTS5's `trigram` tokenizer with `remove_diacritics 1`. Trigrams need no word
boundaries, so search works the same in languages written without spaces (Japanese, Chinese,
Thai). It ignores case and accents, and it needs no per-language stemmer, which keeps the store
language-agnostic. Words shorter than 3 characters can't use a trigram index, so a query
containing one falls back to `LIKE`. Query text is always quoted, so FTS operators in a query are
searched as plain text. The index finds each word as a substring, which alone makes "eau" find
"niveau"; `search.py` then keeps the rows where every word starts a word (after a space,
punctuation or the start), so a word also finds its inflections that add letters at the end
("agua" finds "águas"). It folds case and accents as the keyword rules do (`rules/text.py`):
accents only where they are optional, so a Devanagari nukta or a kana voicing mark still counts. `*word` asks for a fragment anywhere inside words (compounds), and in
scripts written without spaces every word matches anywhere. Words in double quotes are a
phrase: the index is asked for its words of three characters or more (so "corte de água" stays
an index lookup despite "de"), and `search.py` keeps the rows where they follow one another with
only spaces or punctuation between. The same code serves `wavescribe
search`, `/api/search` and everything built on it, and marks the matches in a snippet of about 80
characters.

**Speech audio** is archived as Opus (20 kbit/s, `-application voip`: about 2.5 KB per second of
speech) under `data/audio/<station>/<date>/<segment>.ogg`, encoded by an ffmpeg subprocess on its
own thread behind a bounded queue (a full queue skips the audio, never the text). Replay decodes
it back to 16 kHz PCM with ffmpeg.

**Retention.** Text, translations and their
index cost about 5.5 bytes per character (measured on real transcripts), so four talk stations
with one translation add about 11 GB a year. Forever would break the bounded-disk rule, so
text is kept for `--text-days` (default 365). Speech can't arrive faster than real time, so an age
limit is also a hard size limit, with no feedback loop. Text has no byte cap:
FTS5 frees index pages only when it merges segments (even with `secure-delete`, which is on),
so the file size lags behind deletions and a "delete until under N GB" loop over-deletes. Speech
audio is kept for `--audio-days` (default 7) and capped at `--audio-max-gb` (default 2 GB), oldest
first. Both are checked every ten minutes, as utterances arrive and in the background. Settings →
Storage and privacy on the page changes all three while running (saved in `config/ui.toml`
`[retention]`, `retention.py`). Audio days are a number more than 0 or `"never"` (speech audio
is not recorded); text days a number more than 0 or `"keep"` (no age limit, so watch the disk
figure next to it). 0 days is refused everywhere (`serve`'s options, the page, the API), so a
number never means something else; inside, the store holds 0 for both words. An earlier
version's `audio_days = 0` and `text_days = 0` in `config/ui.toml` meant those, and serve writes
them `"never"` and `"keep"` when it starts. A kind of radio's `text_days` in
`[radio.policy.<class>]` is a number of days more than 0, `"keep"` (as long as this retention)
or `"never"` (no text at all) ([RADIO.md](RADIO.md), *You decide what is kept*). An earlier
`text_days = 0` there still means never: the page's settings are written `"never"` when serve
starts, and `doctor` says so of a stations file, which is never rewritten. Alerts are
kept with their quote (at most one per rule per cooldown, so they stay small). Summaries go
with the text they were made from: when the start of their window is past it, and the newest
200 at most. Music is never stored: the gate drops it before ASR.

## Key decisions (with rationale)

| Decision | Why | Revisit when |
|---|---|---|
| Python 3.12 via uv | ML wheels (MLX, onnxruntime, LiteRT, CTranslate2) lag new Pythons | Deps support 3.13+ |
| An `rtl_sdr` pipe, **never pyrtlsdr** | pyrtlsdr is GPL-3.0 (an import would bind us), and ≥0.4 fails against Homebrew librtlsdr | — |
| ffmpeg as a subprocess only | The Homebrew build is GPL-3.0-or-later | — |
| Own channelizer (numpy/scipy) | Every channel of a dongle is cut from its one `rtl_sdr` pipe, in-process | — |
| An **ASR chain per language** (MODELS.md), with Parakeet-TDT-0.6B-v3 first for European languages | Parakeet is CC-BY-4.0 and ~60× real time on Apple Silicon; Whisper large-v3-turbo (MIT, about 100 languages) covers the rest | Another recogniser measures better on a language |
| Alerts on **source-language** text | Translation is the slowest and least reliable stage, so alerts mustn't wait for it or depend on it | Never |
| **No language is picked for the person**: the home's languages are chosen (asked with the first station, `[home]` in ui.toml, else the stations file's `[defaults] translate_to`); until then stations keep their own words, rule reasons are in the line's language, and a digest, a digest schedule or a list without a language asks for one (`no_language`) | No language is a default or main one: a non-English reader must never get English they didn't ask for, in the first thing they try | Never |
| **Qwen3.5-9B** (4-bit, mlx-lm, GPU) for continuous translation, alerts and secondary languages; **MADLAD-400** (CTranslate2, CPU) as the fallback | Qwen3.5 measured 2.2× faster than MADLAD and better (MEASUREMENTS.md), and Parakeet leaves the GPU 95% idle | Its power draw on battery is too high; a smaller model translates as well |
| **MLX's cache of freed memory held to 1 GB, and cleared before and after every model load** | MLX's own limit is its memory limit (60.8 GB on the 64 GB M1 Max), and Parakeet leaves new buffers in the cache for every new length of utterance: on 120 speech clips its footprint climbed to 15.1 GB, against 2.4 GB held to 1 GB at the same speed, and a translator loading on top peaked at 19.9 GB against 6.6 GB (MEASUREMENTS.md) | Transcription measurably slower, or MLX bounds its cache itself |
| Avoid **Hunyuan-MT, NLLB, SeamlessM4T, MMS** and unlicensed fine-tunes | Their licences exclude the EU, forbid commercial use, or don't exist (LICENSING.md) | — |
| Silero VAD, then **YAMNet** on each utterance | Silero alone treats singing as speech; YAMNet (Apache-2.0) on LiteRT is a 4 MB model and costs ~2–6 ms per utterance | Lyrics leak too often (every verdict is logged) |
| SQLite FTS5 | Zero-ops, offline, searchable | — |
| **Live streams paced in the source** | An HLS stream arrives a whole segment (6–10 s) at a time, and HLS and Icecast servers send 10–20 s at once on connect: passed on as it comes, the page's player drops most of each burst and utterances share one time | The delay matters more than smooth listening, or a stream needs more than 6 s of slack |
| **GPL tools only as separate processes** (ffmpeg's Homebrew build, `rtl_sdr`, `rtl_power`, `rtl_test`, `meshtastic`) | Keeps the code Apache-2.0 | — |
| **Mesh alerts as direct messages through the `meshtastic` program, paced by a floor and a daily cap** | A direct message is acknowledged by the node that gets it, a channel post isn't; the program is GPL-3.0, so it runs apart; the band is shared and a node may send 10% of an hour in Europe | Its output turns out to read otherwise on real nodes, or a mesh with a permissively licensed library is wanted |
| **Alerts as CAP 1.2** (Common Alerting Protocol) events | The standard emergency-alert format, so Wavescribe plugs into alert hubs, dashboards and any other CAP consumer | — |
| **One announcement per sentence; one alert per incident** | One bulletin sentence can trip several rules, and every repeat of a story would announce it again | Missed escalations or too much noise |
| **Confirm before announcing: `min_mentions`, weak topics, `=` terms** | A real event is repeated on every bulletin and names places; a passing reference is said once | A real event is announced late or missed (replay it) |
| **Speak only checked translations, else a fixed phrase** | A translator that answers in the wrong language, or invents content (as MADLAD did in our tests), must never be read aloud | — |
| **A fixed reply for "can't translate"; a remark is never stored as a translation** | Given garbled recognition, the LLM can write about the text instead, which would read as if the station had said it | A real translation is left out (the flag counts them per reason) |
| **A broadcast FM line heard through hiss is flagged `weak`, never dropped; it raises no alert above low and summaries leave it out** | Wide FM has no squelch, and just above the noise the speech model writes plausible sentences with the wrong words, which a keyword can match. A weak station may still be the only one on the air, so its lines stay readable, marked; only what acts on them unattended (alerts, summaries) holds back | A real warning is heard only through hiss and missed, or clean lines get flagged |
| **The user guides ship in the package, and Wavescribe serves them** | Once installed, Wavescribe relies on nothing outside the machine; a guide on the web is gone with the internet | — |
| **Page changes in a separate, machine-written `config/ui.toml`** | Rewriting the hand-edited TOML would drop its comments and layout | — |
| **One home per process, entered with a change of folder at start; one station runner per home, under a `flock`** | Every module's relative `config/` and `data/` path then works in any folder, with nothing passed around; two runners on one home would share one store and the same receivers | Two runners on one home are needed |
| **Network only on a click on this machine, or to destinations the user entered** | Keeps the offline promise while letting the page download models, search catalogues and check streams | — |
| **The assistant may run outside, by the person's choice: a model program they run, or an online service with their key; built in by default, and online only broadcast's words unless they allow more** | People already run model programs, and a larger or faster model online can answer better; offline stays the default, and what leaves is decided by the same per-class policy as everything else, with every kind but broadcast off until the person turns it on and confirms it (nothing hard-forbidden, private radio included: a safe default, a plain warning, an explicit choice). One gate for everything not on this Mac: `mine` names another computer of the person's but changes nothing about what it is sent, since a setting can't prove where an address leads. One client for the common chat format, plus a table of each program's differences, covers them all without an SDK | A program's quirk the table can't express; translation and speech are next to move, through the same client |
| **The feed is text and metadata only; audio stays where it was recorded** | Broadcast audio is copyrighted, and text is ~1,000× smaller over a constrained uplink | — |
| **LLM rules batch per station every ~45 s, on source text** | One prompt per batch keeps the LLM's share of the GPU small (not measured on a long run) | Missed or late events |
| **Overload is shown and shed, never hidden: urgent work displaces station backlog, translations over 5 minutes late are skipped** | Displacing the least urgent station entry keeps rule checks and alert translations running whatever the backlog | Displacement and skipping aren't enough |
| **The page is React + TypeScript + Vite, and the built page is committed** | Most contributors already know React; committing `src/wavescribe/web/dist/` keeps Node off the running machine | — |
| **Own NFM/AM demodulators and RDS decoder** (`dsp/`) | A dongle opens in one process at a time, so its channels share one `rtl_sdr` pipe with the FM stations | A band needs a demodulator we don't have (digital voice is out of scope) |
| **`rtl_power` for scans**, as a subprocess | Already installed with librtlsdr, and fast: the FM band in 3 s, the tuner's whole range in about 30 s | A device without rtl tools (Airspy) |
| **Privacy classes from the band plan, enforced in the store, feed, outputs and alerts; the user sets what is kept, confirming once per kind before listening to radio not meant for the public, keeping more of a kind, or letting it leave** | Laws on radio that isn't broadcast differ by country, and Wavescribe can't know which apply | A default turns out wrong for most users |
| **The station list comes from your own scans**, not a downloaded register | National registers and community lists mostly forbid redistribution or derived works (LICENSING.md, *Radio data*) | An openly licensed station register exists |
| **The background service is a per-user LaunchAgent running serve through `caffeinate -i`** | An agent runs in the user's session, so notifications, `say` and the user's model cache work, and it needs no root | — |
| **Doctor never opens a receiver and never uses the network** | Opening a dongle disturbs the Wavescribe using it, and the self-check must be safe to run at any time, offline | — |
| **Alerts on their way to an output are kept in the store (the `outbox` table), delivered at least once with a delivery id, and given up after `alert_max_age_hours`** | In the store, an undelivered alert survives a restart: one file, one writer, pruned with the rest | A receiver needs order or exactly-once delivery |
| **A Hugging Face file of 100 MB or more downloads over one HTTP stream into a part-file of Wavescribe's own, which the next run continues** | The library's downloads (Xet and HTTP) write a new temporary file on each run and delete it when stopped, so a cut-off file starts again from its beginning; one HTTP stream is about 1.6× slower than Xet on a fast line (a 440 MB file in 25–31 s against 14–19 s) | The library continues a stopped download itself |
| **A Hugging Face model counts as installed only when it is whole on disk** (`modelfiles.py`): each file it downloads (`files`, or all) links to bytes that are there, the files `files` names are there, each has the size it had when its download finished (`models/<id>/files.json`), and safetensors weights are as long as their header says. Otherwise `local_path` is None, `ModelRegistry.damaged` says what, in a few words (the Models row's and `models list`'s `damaged`; `installed()` says to download it again), and the next download removes the damaged files first (the repository's own blob; bytes other repositories share stay) and fetches a big file of the wrong size again | The library counts a revision's folder as downloaded whatever is in it, and takes any file there as done, so a file cut short or deleted stayed broken and failed only at load, in the library's words | Hashing every file at each look: gigabytes read each time |
| Build the glue, reuse components | No existing project covers the use case | A project appears that does |
| **Three clocks** (`clock.py`): the wall clock for what people read, stored times, days, mutes and schedules; `time.monotonic()` (on macOS it stops while the Mac sleeps) for timeouts and how long work has waited (a line waiting for translation, the Listen tab's idleness, the scanner's hold); `elapsed()` (counts sleep, never set) for real time. The pipeline and the alerter are handed the first two and a sleep as a `Clock`, so a test gives them time of its own. Removal by age goes by `PruneClock`: the wall clock, followed back at once but forward only as fast as real time passes, each forward step logged once (`clock_set_forward`). A clock set back more than a minute ends an alert's incident (`CLOCK_BACK_S`); a timed mute never lasts beyond the longest choice (`LONGEST_S`, 25 h). Serve reads the time zone again each minute (`ZoneFollower`, `time.tzset`), so a mute's "tomorrow", digest hours and Ask's "yesterday" follow a change of zone | A laptop's clock is set by hand, by network time when the network comes back, and after a battery ran flat; the lid closes for a night. A clock set a year ahead must not remove a year of text, one set back must not silence alerts for as long, and a night asleep is neither a stuck model nor a stale line; a person who travels keeps local times | A step made while stopped matters: today the prune clock starts from the wall clock |
