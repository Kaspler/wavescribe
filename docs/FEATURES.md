# Features

Everything Wavescribe does today, one line each, grouped by what you want to do, with a link
to how to use it. *(experimental)* marks what is less tried. The [README](../README.md) has
the short version.

[Get started](#get-started) · [Add stations](#add-stations) ·
[Read and listen](#read-and-listen) · [Translate](#translate) ·
[Search, ask and summarise](#search-ask-and-summarise) · [Get alerts](#get-alerts) ·
[Read on phones and other devices](#read-on-phones-and-other-devices) ·
[Connect programs and AI agents](#connect-programs-and-ai-agents) ·
[Find what's on the air](#find-whats-on-the-air) · [Use your receivers](#use-your-receivers) ·
[Listen by hand and watch bands](#listen-by-hand-and-watch-bands) ·
[Privacy and kinds of radio](#privacy-and-kinds-of-radio) · [Manage models](#manage-models) ·
[Keep it running](#keep-it-running) · [Limits](#limits)

## Get started

- [A Mac app](../macos/MAC_APP.md) *(tester build)*: the page in its own window and a menu bar
  icon that keeps listening with the window closed; no Terminal, Homebrew or Python needed.
- [A first screen](GETTING_STARTED.md#2-first-run) that asks what you want to hear: stations
  from around the world, or the radio around you.
- [A first run, step by step](GETTING_STARTED.md#the-first-run): what you want it for, your
  country, your languages, your receivers and the downloads, each step skippable:
  `wavescribe setup`.
- [Terms of use](TERMS.md), accepted once before Wavescribe listens, downloads or sends
  anything, and asked again when they change: `wavescribe terms`.
- [The guides come with it](FEED.md#the-user-guides) and read with no internet.
- [A note on each screen](GETTING_STARTED.md#help-and-about) the first time you open it, and
  again from **About this screen** under the question mark.
- [Short videos beside those notes](COMMANDS.md#wavescribe-guides-videos), when a version comes
  with them, downloaded in one go or removed: `wavescribe guides`.

## Add stations

- [Several stations at once](GETTING_STARTED.md#4-choose-your-stations), each in its own
  language.
- [Internet stations from a directory](GETTING_STARTED.md#4-choose-your-stations), searched by
  name, country or language, also offline once the directory is downloaded.
- [An internet station by its link](GETTING_STARTED.md#4-choose-your-stations): a stream
  address, or an `.m3u` or `.pls` playlist, under Internet → **Paste a link**.
- [A station whose certificate isn't accepted](GETTING_STARTED.md#troubleshooting) says why,
  and how to play it anyway.
- [Hear an internet station before adding it](GETTING_STARTED.md#4-choose-your-stations),
  without transcribing it.
- [Ready-made station lists](GETTING_STARTED.md#4-choose-your-stations): news stations in eight
  languages, the public broadcasters of Spain and Switzerland, and Portugal's national news
  stations.
- [Stations added from the Terminal](COMMANDS.md#wavescribe-stations-add) to the running
  Wavescribe, by stream address or a ready-made list, and listed: `wavescribe stations`.
- [A radio of your own](GETTING_STARTED.md#a-radio-of-your-own-experimental), heard through a
  sound input by cable or held to the microphone (inputs listed as the Mac names them, USB and
  Bluetooth ones included), the Mac's microphone question asked by the Mac app, its level and
  its words tested first, kept
  nowhere; a microphone's sound
  is never kept or played, and what it writes down stays on this computer until you let it out:
  Radio's Add a receiver → A radio of your own, `wavescribe inputs`, `stations add --input`,
  `stations via`, `stations microphone` *(experimental)*.
- [FM radio](GETTING_STARTED.md#9-use-a-radio-receiver-sdr) through a USB RTL-SDR receiver,
  with no internet.
- [Several FM stations on one receiver](HARDWARE.md#planning-frequencies) when they sit close
  together.
- [Several receivers at once](HARDWARE.md#sharing-one-antenna), also sharing one antenna
  through a splitter *(experimental)*.
- [Walkie-talkie (PMR446), amateur, marine and aviation
  channels](RADIO.md#adding-a-frequency-as-a-station) as stations, in NFM and AM
  *(experimental)*.
- [Your own walkie-talkies](RADIO.md#your-own-walkie-talkies) as a station, transcribed, kept
  and sent where you choose once you confirm each.
- [Sound only, transcribe, or transcribe and
  translate](RADIO.md#listen-only-transcribe-or-translate), chosen per station; sound only needs
  no model.
- [Language `auto`](GETTING_STARTED.md#4-choose-your-stations) for a station whose language you
  don't know, or that switches between several.
- [Stations in a file](GETTING_STARTED.md#4-choose-your-stations), `config/stations.toml`,
  started from an example of five countries' public broadcasters.
- [Remote stations](FEED.md#many-places-one-central-server): another Wavescribe's transcripts,
  followed as text (Internet → Paste a link → **Other ways**).

## Read and listen

- [The page in a browser](GETTING_STARTED.md#5-read-along-listen-translate),
  `wavescribe serve`, with three screens: Read, Radio and Internet.
- [A live transcript](GETTING_STARTED.md#5-read-along-listen-translate) of one station, or of
  all side by side, on Read.
- [Speech transcribed](MODELS.md#speech-recognition-chain-default-order) in 25 European
  languages with the default model, and about 100 with Whisper.
- [Most music skipped](MODELS.md#speech-vs-music), so most songs aren't transcribed.
- [A second listen by Whisper](MODELS.md#speech-recognition-chain-default-order) to a line that
  sounded like another language, when Whisper is installed: `wavescribe models recheck off`
  turns it off.
- [Weak FM lines marked](GETTING_STARTED.md#5-read-along-listen-translate) "weak signal":
  they raise no alert above low, and summaries leave them out.
- [Any station played live](GETTING_STARTED.md#5-read-along-listen-translate) with **Hear
  it**, and any line played again from its time.
- [Earlier](GETTING_STARTED.md#earlier): what the stations said before, by day and time, with
  the alerts of that day among the newest kept, and the newest summaries.
- [Each station's card](GETTING_STARTED.md#5-read-along-listen-translate), under the ⋯ of its
  column: Hear it, what is kept, its languages, Edit and Stop.
- [A short menu on what you point at](GETTING_STARTED.md#5-read-along-listen-translate), by
  secondary click, with the actions in sight there, such as Play from here or Copy the line.
- [What a band watch catches](GETTING_STARTED.md#5-read-along-listen-translate) reads like a
  station, and Caught on the air collects open radio caught without being kept *(experimental)*.
- [Text size, theme, look and waterfall colours](GETTING_STARTED.md#5-read-along-listen-translate),
  chosen per device, as is which stations a device shows.
- [Keyboard shortcuts](GETTING_STARTED.md#5-read-along-listen-translate); `?` lists them.
- [The live transcript in the Terminal](GETTING_STARTED.md#5-read-along-listen-translate),
  without the page: `wavescribe listen`.
- [The last lines in the Terminal](COMMANDS.md#wavescribe-recent), with their translations,
  whether Wavescribe runs or not: `wavescribe recent`.

## Translate

- [Each station translated](GETTING_STARTED.md#4-choose-your-stations) into one or more
  languages as it is said, with a model on your Mac.
- [Your languages, asked once](GETTING_STARTED.md#4-choose-your-stations), with the first
  station; until you choose, stations keep their own words.
- [The language to read in](GETTING_STARTED.md#5-read-along-listen-translate) is each reader's
  choice, with or without the original beside it.
- [Alerts in more languages](GETTING_STARTED.md#7-get-alerts) for everyone reading the page or
  the feed (`alert_languages`); a webhook gets an alert in the notification and voice languages.
- [A speech model and a translation model of its
  own](RADIO.md#listen-only-transcribe-or-translate) for a station that needs them.

## Search, ask and summarise

- [Search](GETTING_STARTED.md#6-search-and-ask) everything kept, originals and translations, on
  the page or with `wavescribe search`.
- [Ask](GETTING_STARTED.md#6-search-and-ask) a question in plain words: the answer cites the
  stations and moments it rests on, and follow-up questions carry on.
- [Summary](GETTING_STARTED.md#6-search-and-ask) *(experimental)*: a few points from what was
  said while you were away: `wavescribe digest`.
- [Ask and Summary offer the model they need](GETTING_STARTED.md#6-search-and-ask), and work
  once it's downloaded, without a restart.
- ["What are they talking about now?"](GETTING_STARTED.md#6-search-and-ask) for one station
  *(experimental)*: `wavescribe digest --now`.
- [Summaries on a schedule](GETTING_STARTED.md#7-get-alerts) *(experimental)*, as a quiet
  notification, read aloud if you like, with quiet hours.
- [Past summaries](FEED.md#past-summaries), the newest 200, each kept no longer than the text it
  was made from: `/api/v1/digests`.

## Get alerts

- [Keyword alerts](GETTING_STARTED.md#7-get-alerts): words and phrases per language, matched on
  the station's own words, not on the translation.
- [Example word lists](GETTING_STARTED.md#7-get-alerts) for topics such as power, water and
  civil protection, in nine languages, to adapt; not yet checked by native speakers.
- [The languages a rule matches](GETTING_STARTED.md#7-get-alerts): only those it has words for,
  and Settings → Alerts names the running stations no rule matches yet.
- [A link in each alert](FEED.md#event-format-version-1) (`page_url`), where the machine's
  address is known, that opens the page at that moment.
- [Words suggested by the local model](GETTING_STARTED.md#7-get-alerts) in each station's
  language, which can also confirm each match in context.
- [Regular expressions](GETTING_STARTED.md#7-get-alerts) in a keyword rule, such as a road and
  its number.
- [Rules in plain language](GETTING_STARTED.md#7-get-alerts): describe what you want to hear
  about, and the local model checks for it.
- [A rule's severity](GETTING_STARTED.md#7-get-alerts) decides what happens: a highlight, a Mac
  notification or a spoken alert.
- [Mute a rule for a while](GETTING_STARTED.md#7-get-alerts): its alerts are still listed, and
  nothing is announced or sent: `wavescribe alerts mute`.
- [Alert sounds](GETTING_STARTED.md#7-get-alerts) for high and critical alerts: Wavescribe's
  own, the Mac's, or none.
- [Spoken alerts](GETTING_STARTED.md#7-get-alerts) in the languages you choose, each with its
  own macOS voice.
- [One alert for a story repeated on air](GETTING_STARTED.md#7-get-alerts), with later mentions
  counted.
- [Mentions before alerting](GETTING_STARTED.md#7-get-alerts): a first mention kept as low until
  it is repeated; and **More severe near**, a match raised one level when a place is named with
  it.
- [Silence alert](GETTING_STARTED.md#7-get-alerts) when a station sends no audio for some
  minutes, and a notification when it is back.
- [Traffic alert](GETTING_STARTED.md#7-get-alerts) when an FM station flags a traffic
  announcement in its RDS.
- [Recent alerts on the page](GETTING_STARTED.md#7-get-alerts), and in the Terminal:
  `wavescribe alerts`.
- [Webhooks and live pushes](FEED.md#push-outputs) of alerts or every line, as JSON, CAP 1.2
  XML or text, with filters, retries, signatures and a delivery log.
- [Chat webhooks](FEED.md#push-outputs) to Slack, Discord, Mattermost, Rocket.Chat or Google
  Chat.
- [Phone notifications through ntfy](GETTING_STARTED.md#7-get-alerts), and one-line alerts
  for SMS gateways and pagers.
- [Alerts over a LoRa mesh](GETTING_STARTED.md#7-get-alerts) *(experimental, not yet tried on
  real nodes)*: a direct message to one Meshtastic node.
- [A test of the notification and of each voice](GETTING_STARTED.md#7-get-alerts):
  `wavescribe alerts test`.
- [Rules tried out](GETTING_STARTED.md#7-get-alerts) on a sentence (`alerts check`) or on
  everything kept (`alerts replay`), raising nothing.

## Read on phones and other devices

- [Phones and tablets on the same Wi-Fi](GETTING_STARTED.md#8-read-along-on-your-phone) read
  along and listen, read-only: `wavescribe serve --lan`.
- [Ask from other devices](GETTING_STARTED.md#8-read-along-on-your-phone) only when you allow
  it: `--allow-remote-ask`.
- [Reading over the internet](FEED.md#who-can-read-what) through your own reverse proxy, with
  access codes, or open to anyone through it: `serve --behind-proxy`, `--public-read`.
- [Transcripts of radio that isn't broadcast stay on the
  Mac](GETTING_STARTED.md#10-what-wavescribe-keeps-and-why) by default; an amateur alert reaches
  other devices without its words.

## Connect programs and AI agents

- [A text feed over HTTP](FEED.md#pull-feedv1), `/feed/v1`: live events, and transcripts as
  JSON, NDJSON or CSV.
- [A station's text by day and time](FEED.md#earlier-a-stations-text-by-day-and-time): the days
  it has text on, and the lines around any moment.
- [Access codes (feed tokens)](FEED.md#who-can-read-what) to read or to push, made on the page
  or with `wavescribe token`.
- [An API for programs and agents](API.md), `/api/v1`, for everything the page does but
  play sound and show the guides, with tokens scoped to read, control or admin, limits and an
  audit log.
- [Every API route as a command](COMMANDS.md#wavescribe-api), with the same tokens, scopes and
  limits: `wavescribe api`.
- [One central Wavescribe](FEED.md#many-places-one-central-server) that collects the text of
  many places, by pulling or by taking pushes.
- [Every alert as a CAP 1.2 document](FEED.md#event-format-version-1), marked as made by machine
  and not an official warning: `wavescribe alerts cap`.
- [Monitoring](FEED.md#pull-feedv1): `/healthz` and Prometheus `/metrics`.
- [Started by another program](FEED.md#starting-wavescribe-from-another-program):
  `serve --port auto` writes the port it took to a ready file, and `--parent-pid` stops it with
  that program.
- [Agent tools](AGENT_TOOLS.md#1-mcp-tools-your-agent-can-call) *(experimental)*: an MCP server,
  `wavescribe mcp`, with the API's operations as tools.
- [JSON on the command line](AGENT_TOOLS.md#2-the-command-line---json-and-follow)
  *(experimental)*: `--json` on commands, and `wavescribe follow` for the live feed.

## Find what's on the air

- [Scan a band](RADIO.md#finding-stations) from the Terminal and list its signals, lowest
  frequency first with the strength of each, or sweep again and again to catch radio that talks
  now and then: `wavescribe radio scan`, `--watch`.
- [Look around](RADIO.md#looking-around) on Radio: the free receivers sweep the bands you
  choose, without stopping your stations, and mark what they find: `radio look`.
- [Stations you can add from here](RADIO.md#stations-you-can-add-from-here): after a look
  around, a plan for your receivers, added in one step: `radio plan`.
- [Shortwave finds as signals](RADIO.md#stations-you-can-add-from-here): listed to be heard
  first, never proposed as stations, the likelier ones first: `radio plan`. Scans list nothing
  found on medium wave yet.
- [FM stations named from their RDS](RADIO.md#finding-stations); `radio rds` shows a station's
  name, programme type and radiotext live.
- [Everything an FM station sends about itself](RADIO.md#what-an-fm-station-sends-about-itself-rds)
  (RDS), shown beside the station and given to programs: `wavescribe follow --rds`.
- [Bands on Radio's scale](RADIO.md#finding-stations): click one to read what it is, what is
  kept of it and what was heard on it.
- [What happened on the radio](RADIO.md#what-happened-on-the-radio) over the last week, such
  as receivers overloading or unplugged and signals seen: `radio events`.
- [Band plans by region](RADIO.md#band-plans-and-regions): `radio bands`.
- [A list of everything your scans heard](RADIO.md#finding-stations): `radio heard`.
- [How far each find is identified](RADIO.md#how-far-a-find-is-identified), from where it is
  up to a name the station sends.
- [A short listen to each find](RADIO.md#listening-for-a-moment) on a receiver that is already
  on, to tell speech from music and, where a speech model that tells languages apart is
  running already, which language it sounds like; it keeps no words and no sound. One can be
  asked for at a frequency, and where it hears speech it offers to add the find as a station in
  the language it sounds like: Radio's **Listen for a moment**, `POST /api/v1/radio/moment`,
  `radio moment`.
- [A receiver's own signals (spurs)](RADIO.md#finding-stations), learnt with no antenna, so
  that scans mark them as its own and keep them out of what was heard: `radio spurs`.
- [Found](RADIO.md#found), a tab on Radio: every place found or saved, and what is known of it:
  `wavescribe radio found`.

## Use your receivers

- [The Radio page](RADIO.md#the-radio-page): your receivers on a map of the radio where you
  are, with a waterfall per receiver that keeps ten minutes.
- [A close-up](RADIO.md#the-radio-page) of a band or round a station: its receiver's lane takes the
  dial, fine enough to tell stations 5 kHz apart, ticked by step or channel, and zoomed with the
  keys + − 0; on a phone, a receiver's row opens to it as a strip and the signals as rows:
  `GET /api/v1/receivers/{id}/closeup`.
- [Point and hear](RADIO.md#the-radio-page): click a find, a lane or the scale to play it, on a
  receiver lent for it if none covers it.
- [Drag a receiver](RADIO.md#the-radio-page) to look elsewhere, or step it band by band with
  Page Up and Page Down, and take a move back with Undo: `radio move`.
- [What each look just found](RADIO.md#the-radio-page) is said under the receiver's lane: new,
  back on the air, or not seen just now.
- [A menu per receiver](RADIO.md#the-radio-page): watch a band, look around with it alone, test
  its antenna, or set it aside.
- [Go to any frequency](RADIO.md#the-radio-page) you type, and hear it with the kind of signal,
  squelch, step and channel width you choose; a closed squelch is said, with one press to open it.
- [Now playing](RADIO.md#the-radio-page), a bar at the foot of every page while something plays,
  with Stop, mute, volume, Back to live after a recording, and the tuner on radio.
- [Receivers set up in Radio → My setup](RADIO.md#your-first-receiver): a USB receiver plugged
  in is one press from use, with its gain, centre frequency and a live spectrum.
- [What each receiver is for](RADIO.md#what-each-receiver-is-for): looking around, transcribing
  stations, or both: `radio role`.
- [Set a receiver aside](RADIO.md#setting-a-receiver-aside) for another program until you use it
  again: `radio set-aside`.
- [Antennas per receiver](RADIO.md#my-setup): say which antenna feeds each receiver, and see
  each band as likely, possible or unlikely with it.
- [Each receiver's tuner](RADIO.md#my-setup) (R820T, R828D, E4000, FC0012, FC0013) is read when
  it first opens, with its own range and gain steps.
- [Medium wave and shortwave](RADIO.md#medium-wave-and-shortwave) in AM, 0.5 to 30 MHz, on an
  RTL-SDR Blog V4 or V4L, through its built-in upconverter, with each band's measured gain as a cap
  unless you give one for that tune or station, stepped down by itself while the receiver
  overloads there *(experimental)*.
- [Stations follow the receiver that hears them](RADIO.md#which-receiver-writes-a-station): a
  receiver moved away hands its stations to another that hears them, or they wait, and a station
  pinned to a receiver holds the move back unless you move it anyway.
- [Achievements](RADIO.md#achievements): small firsts Wavescribe notes by itself, such as the
  first line transcribed from a receiver.

## Listen by hand and watch bands

- [Hear whoever talks](RADIO.md#the-radio-page) on a band such as walkie-talkies: it plays
  whichever channel someone talks on, and keeps nothing.
- [Listening by hand](RADIO.md#listening-by-hand): **Hear it** plays any frequency a receiver can
  tune, digital radio too (only noise: nothing decodes it), borrowing a receiver while you
  listen; nothing is stored: `radio hear`.
- [The squelch as a radio's](RADIO.md#listening-by-hand): open where an ordinary radio hisses
  (medium wave, shortwave broadcasting, the single-sideband and digital bands), automatic where
  people talk in bursts; a closed one is said, with one press to open it: `radio hear --squelch`.
- [Whether hearing asks first](COMMANDS.md#wavescribe-radio-take) before it takes a receiver
  from what it runs: `radio take`.
- [Stepping as on a radio](RADIO.md#listening-by-hand): ← and → step by the band's raster or
  channel, and ⌥← and ⌥→ jump to the next signal; on every page the listening bar does the same
  with two pairs of arrows, the step and **Next signal** (↓ ↑, ⌥↓ ⌥↑).
- [Any frequency added as a station](RADIO.md#adding-a-frequency-as-a-station), even one no
  receiver hears yet, or transcribed from the Terminal: `radio tune`.
- [Band watch](RADIO.md#catching-radio-that-only-talks-now-and-then) *(experimental)*:
  transcribes every channel of a band at once: **Watch this band**, or `radio watch`.
- [Caught](RADIO.md#catching-radio-that-only-talks-now-and-then) *(experimental)*, a tab on
  Radio: what a watch caught, by frequency and time: `radio catches`.
- [Events](RADIO.md#catching-radio-that-only-talks-now-and-then), Caught's map: what happened
  over the last hour, day or week, band by band.
- [A name, a note and tags](RADIO.md#catching-radio-that-only-talks-now-and-then) for a
  frequency: `radio note`.

## Privacy and kinds of radio

- **[Local by design](GETTING_STARTED.md#questions)**: out of the box the models run on your Mac,
  with no account and no telemetry, and nothing is sent unless you set it up.
- [The assistant can run elsewhere](MODELS.md#run-a-job-somewhere-else) if you choose, in a
  model program you run or on an online service with your own key; only broadcast radio's words
  go there unless you allow another kind: `wavescribe jobs`.
- [How long text and speech audio are kept](GETTING_STARTED.md#storage-and-privacy) is yours to
  set, and the last 24 hours of what may leave this Mac (broadcast, by default) download as CSV
  or NDJSON, up to 10,000 lines from the oldest.
- [What Wavescribe keeps, and where](GETTING_STARTED.md#storage-and-privacy), with the room its
  models and what it heard take, under **Remove Wavescribe**, and **Forget everything heard**
  for the list of frequencies heard.
- [What is kept of each kind of radio](RADIO.md#you-decide-what-is-kept) is yours to set; by
  default, the words of radio that isn't broadcast are kept a week or less, or not at all, and
  digital radio, which gives none, keeps where and when it was found as long as broadcast's
  words: `radio kept`.
- [What is found of private radio](RADIO.md#what-is-found-of-private-radio) is shown while
  Wavescribe runs and, by default, never saved.
- [Asked once per kind of radio](RADIO.md#what-wavescribe-asks-you-once-per-kind): before
  listening to aircraft, ship and private radio, keeping more of a kind, or letting it leave the
  Mac: `radio confirm`.
- [A confirmation taken back](RADIO.md#what-wavescribe-asks-you-once-per-kind) as easily, each
  saying first what it stops or deletes: `radio confirm --withdraw`.
- [Receive only](RADIO.md#what-wavescribe-does-with-each-kind-of-radio) on the receivers: no
  transmitting, no digital decoder.

## Manage models

- [Models downloaded once](GETTING_STARTED.md#3-download-the-models) from their publishers, only
  what your choices need, on the page or with `wavescribe setup download`; `models fetch` takes
  model ids, or downloads the default set.
- [Models chosen for your Mac](MODELS.md#will-it-fit-settings--languages), job by job, that fit
  it together: `wavescribe models plan`.
- [Downloads you can follow, stop and continue](GETTING_STARTED.md#3-download-the-models), also
  after a restart.
- [A damaged model](GETTING_STARTED.md#3-download-the-models) counts as not downloaded, and only
  what is missing downloads again.
- [Models removed](GETTING_STARTED.md#removing-wavescribe) to free the disk, on the page or with
  `wavescribe models remove`.
- [Each model in plain words](MODELS.md#will-it-fit-settings--languages) under Settings →
  Languages: what it does, its size, whether it fits this Mac, its licence and source.
- [Models and their attribution](LICENSING.md#disclosure-to-users) in the Terminal:
  `wavescribe models list` and `models credits`.
- [A model with terms to accept](MODELS.md#opt-in-and-restricted-models) is used only once you
  accept them: `wavescribe models accept`.
- [A model of your own](MODELS.md#bring-your-own-model) through `config/models.local.toml`.
- [Speech models compared](MODELS.md#speech-recognition-chain-default-order) on a recording of
  one of your internet stations: `wavescribe record`, then `scripts/bakeoff.py` from a source
  checkout.

## Keep it running

- [A background service](GETTING_STARTED.md#11-keep-it-running) that starts at login and
  restarts after a crash: `wavescribe service`.
- [Run from any folder](GETTING_STARTED.md#10-what-wavescribe-keeps-and-why): `--home` or
  `WAVESCRIBE_HOME` names the folder that keeps settings and data.
- [A self-check](GETTING_STARTED.md#troubleshooting) of tools, models, receivers, disk, settings
  and voices: `wavescribe doctor`.
- [A check of one receiver's setup](GETTING_STARTED.md#check-a-receivers-setup), from its USB
  cable to its antenna, saying what is wrong and what to try: `wavescribe doctor --receiver a`.
- [A Health page](GETTING_STARTED.md#health): memory, processor, battery, disk, and how far
  behind each station is.
- [Pause listening](GETTING_STARTED.md#11-keep-it-running) on every station and receiver:
  `wavescribe pause`, then `wavescribe resume`.
- [Stop it from the Terminal](GETTING_STARTED.md#11-keep-it-running), whoever started it:
  `wavescribe stop`, or `POST /api/v1/stop` from another program.
- [Gives way when the Mac can't keep up](GETTING_STARTED.md#11-keep-it-running): the least
  important station's translation pauses and resumes by itself, and transcribing never waits.
- [Translates stored lines afterwards](GETTING_STARTED.md#11-keep-it-running) when you ask:
  `stations translate`.
- [Reconnects by itself](GETTING_STARTED.md#troubleshooting) when an internet stream comes
  back, and [restarts a receiver's stations](HARDWARE.md#limits-today) when it is plugged back
  in.
- [Starts despite a damaged file](GETTING_STARTED.md#troubleshooting), naming the line to fix
  in a file you edit, and setting aside a dated copy of a file Wavescribe writes.
- [Keeps listening on a full disk](GETTING_STARTED.md#10-what-wavescribe-keeps-and-why):
  lines are shown and alerts raised, and nothing new is kept until there is room.
- [Keeps a copy before an upgrade](GETTING_STARTED.md#troubleshooting)
  (`data/wavescribe.schema-<N>.db`), so the version before can be given it back.

## Limits

It runs on macOS on Apple Silicon only. An RTL-SDR Blog V4 or V4L tunes 0.5 to 1766 MHz; other
dongles with the usual tuner (R820T or R828D) tune 24 to 1766 MHz, and other tuners their own
range. Below 30 MHz it hears AM, and CB in NFM where the band plan says so (Europe): no
single sideband. Long wave, the V3's direct sampling and
outside upconverters aren't supported yet.
Ideas and requests are welcome as [issues](https://github.com/Kaspler/wavescribe/issues).
