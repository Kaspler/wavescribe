<h1>
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/lockup-on-dark.svg">
    <img alt="Wavescribe" src="assets/lockup-on-light.svg" height="56">
  </picture>
</h1>

**Wavescribe listens to the radio for you.** It follows several stations at once, writes down
what is said, translates it into your language, and **can alert you when something you care
about comes up**: a road closure, a strike, a water cut, a wildfire. It works with internet radio,
and with FM and other radio through an inexpensive RTL-SDR receiver. Everything runs on your Mac
by default, with no account; nothing goes online unless you choose it.

![The Wavescribe page on a test setup with made-up stations: the Radio screen looking around the bands and putting what it finds on one scale, the Read screen with two Dutch stations written down in English and a "Roads closed" alert arriving, and a question answered with a line one station said](assets/demo.gif)

*A test setup: the stations are made up and their lines, translations and answers are scripted.*

Early alpha, for macOS on Apple Silicon: a Mac app *(tester build)*, or from the source in the
Terminal.
**[Getting started](docs/GETTING_STARTED.md)** · [Documentation](#documentation)

**Not a safety system.** Wavescribe can miss an announcement, or raise an alert for something
that wasn't said: reception drops, speech recognition and machine translation make mistakes, and
this is early software. Use it to stay informed, never as your only source where life, health or
property is at stake: follow official warnings and the emergency services.

## What it's for

Radio is live, in one language, one station at a time, and gone once it's said. Wavescribe
writes it down, translates it and keeps it, so it can be read, searched and acted on.

**To understand it**

- **Where you don't speak the language.** Read local news and official announcements in your own
  language, and get an alert for what matters to you: a wildfire, a flood warning, a strike, a
  road closure, a power or water cut.
- **Learning a language, or keeping up with home.** Real radio, each sentence next to its
  translation, and any sentence can be played again.
- **Radio you can read.** For deaf and hard-of-hearing people, radio as text, sentence by
  sentence, a few seconds behind the broadcast (about ten when someone talks without a pause),
  on the Mac or on a phone. Speech recognition makes mistakes; this is not a certified captioning
  service.
- **Out of curiosity.** Plug in a receiver and see what is on the air around you: one scan lists
  the stations it hears, with their names where they send one.

**To keep track and act**

- **Many stations, one reader.** Journalists, researchers, OSINT analysts and media monitors
  follow several stations in several languages, search everything that was said, and ask
  questions that are answered with the quoted moments.
- **Automations.** An alert can call a webhook, so a home-automation system or a chat bot can act
  on it: flash a lamp, post a message, send one short line to an SMS gateway or a pager.
- **Alerts on your phone.** As notifications through an ntfy server, your own or a public one.
- **Give your AI agent a radio.** An AI agent can search what was said, ask about it, and wait for
  alerts to act on, through an MCP server or JSON on the command line; experimental, see
  [Agent tools](docs/AGENT_TOOLS.md).
- **One listener, many readers.** One Mac follows the radio and everyone on the same Wi-Fi reads
  along on a phone: a household, a club, a community centre.

**Where there's no internet**

- **Off the grid.** On a boat, in a campervan or a cabin: with a receiver it needs no internet.
- **When the power and the networks go down.** Broadcast radio keeps working. During the power
  cut of 28 April 2025 in Spain and Portugal, radio was how people learned what was going on, in
  Spanish and Portuguese only.
- **When the internet and the mobile network are down.** An alert can go over a LoRa mesh to a
  Meshtastic® node someone carries (experimental).

## Quick start

You need a Mac with Apple Silicon, 16 GB of memory or more, and about 9 GB of free disk for the
app and its models (11 GB from the source). No receiver is needed to try it: start with internet
radio.

**The Mac app** *(tester build, macOS 15.2 or later)* needs no Terminal, Homebrew or Python.
Download `Wavescribe-<version>.dmg` from [Releases](https://github.com/Kaspler/wavescribe/releases),
open it and drag **Wavescribe** into **Applications**. The app isn't signed by a registered
developer, so macOS stops it the first time:

1. Open Wavescribe from Applications. macOS says it could not verify the app: click **Done**.
2. Open **System Settings → Privacy & Security**. Near the bottom it says Wavescribe was
   blocked: click **Open Anyway** and confirm with your password.
3. The window shows the page, and Wavescribe's icon is in the menu bar. From then on it opens
   as usual.

The page then downloads the models your choices need. [The Mac app](macos/MAC_APP.md) covers
the rest: the menu bar, notifications, the command line, a newer version and removing it.

**From the source**, with [Homebrew](https://brew.sh):

```sh
git clone https://github.com/Kaspler/wavescribe.git
cd wavescribe
brew install ffmpeg uv librtlsdr        # librtlsdr only for an RTL-SDR receiver
uv sync
uv run wavescribe models fetch          # about 8 GB: half an hour at 35 Mbit/s
uv run wavescribe serve --open          # opens the page: pick stations and read along
```

Already have ffmpeg and uv? Any recent version works. Those models transcribe 25 European
languages; for others, also run `uv run wavescribe models fetch whisper-large-v3-turbo` (1.5 GB).

The first start has no stations: the page asks **What do you want to hear?** and offers two
doors: stations from around the world (Internet: a directory by country and language, or the link
to a station's sound) and the radio around you (Radio, with a USB radio receiver).

For news stations in eight languages, ready to try (choose the language to read them in under
Settings → Languages):

```sh
uv run wavescribe serve --config config/stations.world.example.toml --open
```

A few more commands:

```sh
uv run wavescribe serve --lan           # phones on the same Wi-Fi read along (read-only, no
                                        # login: only on a network you trust)
uv run wavescribe search "água"         # search everything heard
uv run wavescribe alerts test           # check notifications and the spoken-alert voices
uv run wavescribe radio scan a fm       # find FM stations with receiver `a`
```

[Getting started](docs/GETTING_STARTED.md) goes through stations, alerts, phones and a radio
receiver step by step.

## Hardware

- **None:** internet radio needs only the Mac.
- **Starter:** one RTL-SDR Blog V4 receiver and its antenna (about €40–60): a few FM stations
  that sit close together, station finding, and listening to any frequency. Wavescribe is
  tested with the RTL-SDR Blog V4 family; [HARDWARE.md](docs/HARDWARE.md#what-to-buy) says
  which other USB receivers work.
- **More stations:** three receivers behind one antenna and a splitter (about €150–250).

[docs/HARDWARE.md](docs/HARDWARE.md) says which Mac, what to buy, which antenna and how to
connect it.

## What it does

What is implemented, one line each, with a link to how to use it. *(experimental)* marks what
is less tried.

**Stations and sources**

- [A first screen](docs/GETTING_STARTED.md#2-first-run) that asks what you want to hear:
  stations from around the world (Internet) or the radio around you (Radio); later, **Add a
  station** asks the same.
- [A first run, step by step](docs/GETTING_STARTED.md#the-first-run), on the page after the terms
  (five pages, each skippable, again from Settings → About), from the Terminal or a program: what you want it for, the country you choose (it sets the band plan), the languages,
  the kinds of radio there, and whether each goal is ready with no internet, with the downloads
  in the order that makes something work soonest: `wavescribe setup`.
- [Terms of use](docs/TERMS.md), read and accepted before anything receives, downloads,
  processes or sends; kept on this Mac only and never accepted for you; a changed text asks
  again. Always under Help and in Settings → About on the page, and `wavescribe terms`.
- [Several stations at once](docs/GETTING_STARTED.md#4-choose-your-stations), each in its own
  language.
- [Internet radio from a station directory](docs/GETTING_STARTED.md#4-choose-your-stations) on
  Internet, searched by name, country or language, offline too once downloaded.
- [An internet station by its link](docs/GETTING_STARTED.md#4-choose-your-stations) (its stream
  address, or an `.m3u` or `.pls` playlist) under Internet → **Paste a link**, which tells them
  apart.
- [A station whose certificate isn't accepted says why](docs/GETTING_STARTED.md#troubleshooting)
  in plain words, with the two ways on: its http:// address, or allowing that one station's
  certificate knowingly.
- [Hear an internet station before adding it](docs/GETTING_STARTED.md#4-choose-your-stations):
  **Hear it** on Internet plays it, nothing is written down, and it stops once nobody listens.
- [A ready-made list of news stations](docs/GETTING_STARTED.md#4-choose-your-stations) in eight
  languages, and smaller lists of one country's public broadcasters (Portugal, Spain,
  Switzerland).
- [Stations added from the Terminal](docs/COMMANDS.md#wavescribe-stations-add) to the running
  Wavescribe, by stream address or a whole ready-made list, and listed with what runs:
  `wavescribe stations`.
- [FM broadcast radio](docs/GETTING_STARTED.md#9-use-a-radio-receiver-sdr) through a small USB radio
  receiver (sold as RTL-SDR), with no internet.
- [Several FM stations on one receiver](docs/HARDWARE.md#planning-frequencies) when they sit close
  together.
- [Several receivers at once](docs/HARDWARE.md#sharing-one-antenna), also sharing one antenna
  through a splitter (experimental).
- [Walkie-talkie (PMR446), amateur, marine and aviation
  channels](docs/RADIO.md#adding-a-frequency-as-a-station) as stations, in NFM and AM
  (experimental).
- [Your own walkie-talkies](docs/RADIO.md#your-own-walkie-talkies): confirm listening, add the
  channel as a station, keep its words, let it leave; each your recorded choice, each taken back
  under Settings → Storage and privacy, or `radio confirm` and `radio kept`.
- [Sound only, transcribe, or transcribe and
  translate](docs/RADIO.md#listen-only-transcribe-or-translate), chosen per station when you add
  it and later on its card; sound only needs no model.
- [Language `auto`](docs/GETTING_STARTED.md#4-choose-your-stations), for a station whose language
  you don't know or that switches between several.
- [Stations in a file](docs/GETTING_STARTED.md#4-choose-your-stations), `config/stations.toml`,
  begun from an example of five countries' public broadcasters; what you change on the page is
  kept apart from it.
- [Remote stations](docs/FEED.md#many-places-one-central-server): what another Wavescribe
  transcribes, followed as text (Internet → Paste a link → **Other ways**).

**Reading and listening**

- [A page in the browser](docs/GETTING_STARTED.md#5-read-along-listen-translate),
  `wavescribe serve`: its three places are Read, Radio and Internet; Read has the live transcript
  of one station, or of all side by side.
- [Transcribes speech](docs/MODELS.md#speech-recognition-chain-default-order) in 25 European
  languages with the default model; about 100 with Whisper, a second download.
- [Skips most music](docs/MODELS.md#speech-vs-music), so most songs aren't written down.
- [A second listen by Whisper](docs/MODELS.md#speech-recognition-chain-default-order) to a line in
  another language than the station's, when Whisper is installed; it can be switched off in
  Settings → Languages or with `wavescribe models recheck off`, which frees the memory Whisper
  holds for it.
- [Weak FM lines marked](docs/GETTING_STARTED.md#5-read-along-listen-translate): a line heard
  through hiss on a receiver says "weak signal", raises no alert above low, and summaries leave
  it out.
- [Plays any station live](docs/GETTING_STARTED.md#5-read-along-listen-translate) with **Hear it**
  at the head of its column, and any line again from its time.
- [Earlier](docs/GETTING_STARTED.md#earlier), beside Live in Read: what the
  stations said before, by day and time, an alert's mark going to its moment, with the latest
  summaries and alerts beside them.
- [Each station's card](docs/GETTING_STARTED.md#5-read-along-listen-translate), under the ⋯ of its
  column: Hear it, what is kept of it, its languages, copying its name or address, Edit and Stop.
- [A short menu on what you point at](docs/GETTING_STARTED.md#5-read-along-listen-translate): a
  secondary click (or Ctrl-click, or Shift+F10) on a station, a line, a caught alert or an
  Internet row repeats the actions in sight there, such as Play from here, Show on the dial (a
  line heard on the radio), Copy the line or Copy with time and station; on Radio, on a mark on
  the scale, a band's name, a row of a band's list or an entry in Caught, with Copy the
  frequency.
- [What a band watch catches reads like any station](docs/GETTING_STARTED.md#5-read-along-listen-translate),
  each line with its channel, and one feed, Caught on the air, holds the open radio caught without
  being kept (experimental).
- [Text size, light or dark theme, the look (Chart, Warm or Carbon) and the waterfall's colours](docs/GETTING_STARTED.md#5-read-along-listen-translate)
  per device: Aa in Read for the reading choices, Settings → Display for how the page looks,
  and **Edit list** in the station list for which stations a device shows.
- [Keyboard shortcuts](docs/GETTING_STARTED.md#5-read-along-listen-translate) on the page; `?` lists
  them.
- [The same transcript in the Terminal](docs/GETTING_STARTED.md#5-read-along-listen-translate),
  without the page: `wavescribe listen`.
- [The last lines in the Terminal](docs/COMMANDS.md#wavescribe-recent), of every station or a
  few, with their translations, whether Wavescribe runs or not: `wavescribe recent`.

**Translation**

- [Translates each station](docs/GETTING_STARTED.md#4-choose-your-stations) into one or more
  languages as it is said, with a model on your Mac.
- [Your languages, asked once](docs/GETTING_STARTED.md#4-choose-your-stations), with the first
  station, for every station that names none, summaries and rule reasons; none is ever picked
  for you, and until you choose, stations keep their own words.
- [The language to read in](docs/GETTING_STARTED.md#5-read-along-listen-translate) is each reader's
  choice, with or without the original beside it.
- [Alerts in further languages](docs/GETTING_STARTED.md#7-get-alerts), for readers and webhooks
  (`alert_languages`).
- [A speech model and a translation model of its
  own](docs/RADIO.md#listen-only-transcribe-or-translate) for a station that needs them.

**Alerts**

- [Keyword alerts](docs/GETTING_STARTED.md#7-get-alerts): words and phrases per language, matched on
  the station's own words, not on the translation.
- [Example word lists](docs/GETTING_STARTED.md#7-get-alerts) for the topic rules (power, water,
  civil protection, hazards…) in German, English, Spanish, French, Hebrew, Italian, Polish,
  Portuguese and Ukrainian, to adapt to where you are: written by the project and checked with
  test sentences, not yet by native speakers; each is a file you can edit.
- [The languages a rule matches](docs/GETTING_STARTED.md#7-get-alerts): a keyword rule matches only
  the languages it has words for, and the example lists are in the language their file names;
  Settings → Alerts shows each rule's languages and names the running stations no keyword rule
  matches yet.
- [A link in every alert](docs/FEED.md#event-format-version-1) (`page_url`) that opens the page at
  that alert and what was said.
- [Words suggested by the local model](docs/GETTING_STARTED.md#7-get-alerts) in each station's
  language; it can also confirm each match in context.
- [Regular expressions](docs/GETTING_STARTED.md#7-get-alerts) (regex) in a keyword rule, such as a
  road and its number.
- [Rules in plain language](docs/GETTING_STARTED.md#7-get-alerts): describe what you want to hear
  about, and the local model checks for it (LLM rules); the alert marks the words it relied
  on, only when they are in the line as written.
- [A rule's severity](docs/GETTING_STARTED.md#7-get-alerts) decides what happens: a highlight in the
  transcript, a Mac notification, a spoken alert.
- [Mute a rule for a while](docs/GETTING_STARTED.md#7-get-alerts): an hour, until tomorrow or until
  switched back on; its alerts are still listed, marked muted, and nothing of them is announced
  or sent: `wavescribe alerts mute`.
- [Alert sounds](docs/GETTING_STARTED.md#7-get-alerts) of Wavescribe's own, Valve or Wood, for
  high and critical alerts, to hear on the page before choosing; or the Mac's own sound, or none.
- [Spoken alerts](docs/GETTING_STARTED.md#7-get-alerts) in the languages you choose, each with its
  own macOS voice.
- [One alert for a story repeated on air](docs/GETTING_STARTED.md#7-get-alerts): further mentions
  are counted, with a reminder while it goes on.
- [Silence alert](docs/GETTING_STARTED.md#7-get-alerts): a station that sends no audio for some
  minutes, and a notification when it is back.
- [Traffic alert](docs/GETTING_STARTED.md#7-get-alerts): an FM station flags a traffic announcement
  in its RDS.
- [Recent alerts on the page](docs/GETTING_STARTED.md#7-get-alerts), to play or to find in the
  transcript; `wavescribe alerts` lists them.
- [Webhooks and live pushes](docs/FEED.md#push-outputs): alerts, or every line, sent to your own
  program, a chat bot or home automation as JSON, CAP 1.2 XML or text, with filters, retries (an
  alert that hasn't got there waits through a restart), signatures and a delivery log.
- [Chat webhooks](docs/FEED.md#push-outputs): alerts, or every line, as a message in Slack,
  Discord, Mattermost, Rocket.Chat or Google Chat, through the channel's incoming webhook.
- [Phone notifications through ntfy](docs/GETTING_STARTED.md#7-get-alerts) on a server you name,
  and alerts as one short line for SMS gateways and pagers.
- [Alerts over a LoRa mesh](docs/GETTING_STARTED.md#7-get-alerts) (experimental, not yet verified
  on real nodes): a direct message to one Meshtastic node, with no internet on the way.
- [A test of the notification and of each voice](docs/GETTING_STARTED.md#7-get-alerts):
  `wavescribe alerts test`.
- [Rules tried on a sentence](docs/GETTING_STARTED.md#7-get-alerts) (`alerts check`) or on
  everything heard so far (`alerts replay`); nothing is raised.

**Finding radio and watching bands**

- [Scans a band](docs/RADIO.md#finding-stations) from the Terminal and lists the signals it
  finds, strongest first: `wavescribe radio scan`.
- [Look around](docs/RADIO.md#looking-around) on Radio: choose the groups of bands to look in
  (once: then it looks there at once, "Looking in: … · change" under it; choosing asks nothing),
  and every free receiver sweeps a share of them, never
  a band you left out, with the time it takes said first. A receiver that hears nothing on FM
  radio, where stations are always on, hands it to another, and the look says to check its
  antenna. Your stations always come first. While it runs, each receiver's window glides to the
  stretch it sweeps and its lane shows that stretch, its finds as they come and its spectrum once
  swept; while it names the FM stations it found, the lane shows the waterfall of the part it
  listens to, in its place in the stretch. Then it walks what it swept window by window, each
  receiver's window gliding along with its live waterfall, the window count in its lane and each
  find's rungs of how far it is identified, the time left said above. What it finds, and what a scan of a band finds, shows as marks on the Radio screen.
- [Stations you can add from here](docs/RADIO.md#stations-you-can-add-from-here): after a look
  around, what was found (talk or music; kinds that ask first only counted, each with its tick to
  confirm listening to it there), a plan for your
  receivers by one plain rule (which receiver moves where, what doesn't fit and why, what one
  more receiver would reach) and adding it in one step: on the Radio page from the finished
  look's line (a little map of where the receivers would go and which stay free; a tick asks
  for the plan of that choice); `radio plan` in a terminal.
- [FM stations named from their RDS](docs/RADIO.md#finding-stations); `radio rds` shows one
  station's name, programme type and radiotext live.
- [Everything an FM station sends about itself](docs/RADIO.md#what-an-fm-station-sends-about-itself-rds) (RDS): name, programme
  type, traffic flags, radiotext with a song's title and artist, music or speech, stereo, the
  station's clock; on the page, beside the station on Read and Radio: what is on, a traffic
  announcement now, the programme type, and folded, its other frequencies and its clock; for
  programs, now and as it changed, through the API, the live events and `wavescribe follow --rds`.
- [Bands on Radio's scale](docs/RADIO.md#finding-stations): click one to read what it is, what is
  kept of that kind of radio and what was heard on it, each a press from Hear it or Add as a station.
- [The Radio page](docs/RADIO.md#the-radio-page): your receivers on a map of the radio where you
  are, with one receiver's reach lit beside the scale in its colour, each band likely, possible or
  unlikely with its antenna and why on hover (one line names each receiver's antenna, with the way
  to change it), zoomed up to 16 times and scrolled without moving anything, what you hear
  marked on it with its frequency, a waterfall per receiver keeping ten minutes, each line at its
  own frequencies and time so a move never clears it, with marks where something was seen
  (a station that leaves the air stays as a ghost), what each sweep or look just found said under
  the lane for a few seconds (new, back on the air, not seen just now, still there) with a soft note
  while the screen is in front (muted by the speaker by the scale) and counted on a look's line,
  point and hear: a click on a lane, a find or a dot on the scale plays it, or Tab to it and Enter,
  the pointer's label saying what is there (and where the antenna is weak, or the window's edge),
  a receiver lent by itself where none holds it (asked once if it would stop your stations, sent
  back when you stop, or kept there), why it can't play said in the listening bar, a key to the
  dots under the scale; drag a receiver's handle to look elsewhere or step it with
  the keys, Page Up and Page Down band by band, gliding there, lent for the look (asked once if it
  would stop your stations; Keep it here or Send it back from its lane; an older Wavescribe moves
  it for good and says what changed, with Undo;
  a pin marks one that one of your stations is pinned to, and says why it resists), a menu per
  receiver from its chip or its lane (right-click or Shift+F10 too: watch a band with it, look around with it alone (a look
  given only it, walked window by window after its quick pass, its lane live and each find's rungs shown), test its
  antenna, set it aside for another program and use it again; for one not plugged in, its dimmed lane says so, with Remove…
  to My setup; the same items in Selected when the receiver is chosen), Add a receiver beside them
  and in the narrow list (what the Mac sees that isn't used yet, each with Use it, or by its
  serial number; one sharing its serial with another says so in its place, with the hardware guide), go to any
  frequency you type (a digit anywhere on the page starts it), hear any point a receiver covers (with its kind of signal, squelch, step and
  channel width set by hand, and ⌥← ⌥→ to jump to the next signal), name a frequency, and add what
  you find as a station on whichever receiver covers it.
- [What happened on the radio](docs/RADIO.md#what-happened-on-the-radio), up to a week back: when
  each of your stations was written, when a receiver overloaded, was unplugged or was held by another
  program, what was seen on open radio, and when someone talked on private radio (until you
  confirm you may listen to it, its channel and time only; kept only while serve runs unless you
  keep its text):
  `radio events`.
- [Now playing](docs/RADIO.md#the-radio-page): one bar at the foot of every page while something
  plays, with Stop, mute, volume, and Back to live after a recording; on radio it is the tuner: the
  frequency typed over, steps by the step chosen there (↓ ↑, Shift for ten), the receiver, Escape or ⌘. to stop.
- [Band plans by region](docs/RADIO.md#band-plans-and-regions) (Europe, Africa and the Middle East,
  the Americas, Asia-Pacific, Japan): `radio bands`.
- [A list of everything your scans heard](docs/RADIO.md#finding-stations), kept on the Mac:
  `radio heard`. Private radio is listed only until Wavescribe stops, unless you keep its text.
- [How far each find is identified](docs/RADIO.md#how-far-a-find-is-identified): where it is,
  its shape, its sound and what it is, each saying only what was measured; only a name the
  station sends confirms it. A receiver whose window holds a find, free or writing stations,
  [listens for a moment](docs/RADIO.md#listening-for-a-moment) (speech or music, the language
  it sounds like where a Whisper is loaded already, an FM station's name), keeping nothing. Ignore one to stop its "New here". On Radio, a find's panel shows
  the four rungs as the server says them; after a sweep, **Add as a station** first and **Stay
  here to learn more** after it.
- [A receiver's own signals (spurs)](docs/RADIO.md#finding-stations), learnt with no antenna so that
  scans leave them out: in My setup, or `radio spurs`.
- [Receivers set up in Radio → My setup](docs/RADIO.md#your-first-receiver): a USB receiver
  plugged in is one press from use; gain, centre frequency, and a live spectrum to test the
  antenna. One that isn't plugged in says so, with
  [Remove](docs/RADIO.md#which-receiver-writes-a-station) and what it takes with it.
- [What each receiver is for](docs/RADIO.md#what-each-receiver-is-for): looking around,
  writing stations, or both; a default you can change, which a look around follows without
  stopping anything: `radio role`.
- [Asked once per kind of radio](docs/RADIO.md#what-wavescribe-asks-you-once-per-kind), at the
  moment it matters, in one sentence: before listening to aircraft and ship radio or
  walkie-talkies, before keeping a kind's words longer than its default, or its sound, and before
  letting a kind other than broadcast leave the Mac; looking around asks nothing. On the page the sentence shows
  where you make the change, unticked, with the kind's warning beside it; nothing is forbidden to
  you, and digital radio says plainly that it isn't decoded. Taken back as easily: in a band's guide on Radio or under
  the kind in Settings, or `radio confirm --withdraw`, each saying first what it stops or
  removes (taking back keeping more removes what it kept, and asks once from a terminal).
- [Set a receiver aside](docs/RADIO.md#setting-a-receiver-aside) to use it with another program:
  Wavescribe lets it go and doesn't open it until you use it again; another receiver covers its
  stations where one can: `radio set-aside`.
- [Antennas and tuners per receiver](docs/RADIO.md#my-setup) in My setup: say which
  antenna feeds each receiver and where it stands, and see each band of your region as likely,
  possible or unlikely with it, with the reason in a line (an estimate from its kind, length and
  place, never a measurement; also over the API, before saving); each receiver's tuner (R820T, R828D,
  E4000, FC0012, FC0013) is read when it is first opened, by a station, a waterfall or a scan,
  with its own range and gain steps.
- [Achievements](docs/RADIO.md#achievements): six small firsts Wavescribe notes by itself, such as
  the first line written from a receiver, quietly beside Earlier in Read, as a short note above
  Radio's map the moment one is reached, and as "5 of 11" in Radio's receivers' row.
- [Hear whoever talks](docs/RADIO.md#the-radio-page), in a band's view on Radio: on a band whose
  channels talk now and then, such as walkie-talkies, plays whichever channel someone talks on, in
  what a receiver covers; a busy channel can be skipped, and nothing is kept.
- [Listening by hand](docs/RADIO.md#listening-by-hand): **Hear it** on Radio plays any frequency a
  receiver can tune to, or a click in its lane, borrowing a receiver for as long as you listen
  (asking first if that stops anything), with the kind of signal, squelch and channel width under
  Details and the step in Now playing; nothing is stored. A receiver can be lent the same way just
  to look anywhere its tuner reaches.
- [Stepping as on a radio](docs/RADIO.md#listening-by-hand): ← and → step the frequency selected
  on Radio by the band's raster or channel by channel, ten at a time with Shift; ⌥← and ⌥→ jump
  to the next signal; Now playing's ▼ ▲ (↓ ↑) step too.
- [Any frequency added as a station](docs/RADIO.md#adding-a-frequency-as-a-station), even one no
  receiver hears now: it is saved and waits, with one line saying so and the move that starts it,
  until a receiver is there; or transcribed from the Terminal with `radio tune`.
- [Stations on whichever receiver hears them](docs/RADIO.md#which-receiver-writes-a-station):
  moving a receiver takes along what it still hears, starts what it comes to, and Undo puts it
  back; a station pinned to a receiver keeps it there.
- [Band watch](docs/RADIO.md#catching-radio-that-only-talks-now-and-then) (experimental):
  transcribes every channel of a band at once, such as walkie-talkies, and says first what that
  kind of radio keeps: **Watch this band** on Radio, or `radio watch`.
- [Caught](docs/RADIO.md#catching-radio-that-only-talks-now-and-then) (experimental), a tab on
  Radio: what a watch caught, by frequency and time, with its words and Read this moment, narrowed
  to one band or to speech only: `radio catches`.
- [Found](docs/RADIO.md#found), the tab after Caught on Radio: every place found or saved,
  with what was learnt about it and whether it is still on the air, by band; a click shows it,
  Enter hears it, ticks add them as stations, check them again or forget them. **Save** in the
  listening bar and under Selected keeps a place there, with a name and a note if you like; a
  saved place is not listened to. `wavescribe radio found` and the API list them too, newest
  first.
- [Events](docs/RADIO.md#catching-radio-that-only-talks-now-and-then), Caught's map on Radio: what
  happened over the last hour, day or week, a row per band at its height on the scale, catches as
  dots and alerts from your stations as diamonds, one choice shared with Caught.
- [A name, a note and tags](docs/RADIO.md#catching-radio-that-only-talks-now-and-then) for a
  frequency, in Radio's Selected or Caught: `radio note`.
- [Asks before listening](docs/RADIO.md#what-wavescribe-does-with-each-kind-of-radio) to radio that
  isn't broadcast or amateur: aircraft, ships, walkie-talkies.
- [What is kept of each kind of radio](docs/RADIO.md#you-decide-what-is-kept) is yours to set; by
  default, radio that isn't broadcast is kept for a few days or not at all, and of digital radio,
  which gives no words, where and when it was found: Settings → Storage and privacy, or
  `radio kept`.
- [What is found of private radio stays in memory](docs/RADIO.md#what-is-found-of-private-radio):
  by default, the walkie-talkies, CB and anything unlisted that a scan, a look around or a
  receiver finds are shown while Wavescribe runs and never written, and the log never says
  where; finds an earlier version wrote are removed at start.
- [Receive only](docs/RADIO.md#what-wavescribe-does-with-each-kind-of-radio) on the receivers:
  no transmitting, no digital decoder.

**Search, Ask and summaries**

- [Search](docs/GETTING_STARTED.md#6-search-and-ask) everything heard, originals and translations,
  in any language: on the page or with `wavescribe search`.
- [Ask](docs/GETTING_STARTED.md#6-search-and-ask) a question in plain language: the answer cites the
  stations and moments it rests on, which can be played while their sound is kept; follow-up
  questions carry on from the last two answers, until **New conversation**.
- [Summary](docs/GETTING_STARTED.md#6-search-and-ask) (experimental): a few points from what was
  said while you were away: `wavescribe digest`.
- Ask and Summary [offer the model they need](docs/GETTING_STARTED.md#6-search-and-ask) where
  you are, and work once it's downloaded, without a restart.
- ["What are they talking about now?"](docs/GETTING_STARTED.md#6-search-and-ask) for one station
  (experimental): `wavescribe digest --now`.
- [Summaries on a schedule](docs/GETTING_STARTED.md#7-get-alerts) (experimental), as a quiet
  notification, read aloud if you like.
- [Past summaries kept](docs/FEED.md#past-summaries), asked for or on a schedule, as long as the
  text they were made from: `/api/digest/past`.
- [How long text and speech audio are
  kept](docs/GETTING_STARTED.md#storage-and-privacy) is yours to set; the page
  downloads the last 24 hours as CSV.
- [What Wavescribe keeps, and where](docs/GETTING_STARTED.md#storage-and-privacy), listed with
  the room each takes under Settings → Storage and privacy, and **Forget everything heard** for
  the list of frequencies heard on the air.

**Phones and other readers**

- [Phones and tablets on the same Wi-Fi](docs/GETTING_STARTED.md#8-read-along-on-your-phone) read
  along and listen, read-only: `wavescribe serve --lan`.
- [Ask from other devices](docs/GETTING_STARTED.md#8-read-along-on-your-phone) only when you allow
  it: `--allow-remote-ask`.
- [Reading over the internet](docs/FEED.md#who-can-read-what) through your own reverse proxy:
  `serve --behind-proxy`, with access codes (read tokens).
- [Radio that isn't broadcast stays on the
  Mac](docs/GETTING_STARTED.md#10-what-wavescribe-keeps-and-why) by default: other devices don't see
  it.

**For other programs and agents**

- [A text feed over HTTP](docs/FEED.md#pull-feedv1), `/feed/v1`: live events, and what was said as
  JSON, NDJSON or CSV.
- [A station's text by day and time](docs/FEED.md#earlier-a-stations-text-by-day-and-time): the
  days it has text on, in the reader's time zone, and the lines around any moment.
- [Access codes (feed tokens)](docs/FEED.md#who-can-read-what), to read or to push, made on the page or with
  `wavescribe token`.
- [An API for programs and agents](docs/API.md), `/api/v1`: what was said, search, questions to the
  local model, alerts and live events (SSE or NDJSON), the stations and how listening stands,
  finding internet stations, the receivers, scans, looking around, tuning, scanning and hearing
  by hand, what was found and caught, a plan for the receivers, translating stored lines
  afterwards, the first run, the terms of use, and the settings, models and licences, alert
  rules, outputs and tokens, with a token scoped to read, control or admin, checked against one route table, with
  limits and an audit line.
- [One central Wavescribe](docs/FEED.md#many-places-one-central-server) that collects the text of
  many places, by pulling or by taking pushes.
- [Every alert as a CAP 1.2 document](docs/FEED.md#event-format-version-1) (Common Alerting
  Protocol): `wavescribe alerts cap`.
- [Monitoring](docs/FEED.md#pull-feedv1): `/healthz` and Prometheus `/metrics`.
- [Started by another program](docs/FEED.md#starting-wavescribe-from-another-program):
  `serve --port auto` takes a free port and writes where it listens to a ready file;
  `--parent-pid` stops it with that program; `/api/hello` and the status event also say how
  model downloads are going.
- [Agent tools](docs/AGENT_TOOLS.md#1-mcp-tools-your-agent-can-call) (experimental): an MCP server,
  `wavescribe mcp`, with the API's operations as tools: search, ask, summarise and wait for
  events with a `read` token, run stations and receivers with a `control` one.
- [JSON on the command line](docs/AGENT_TOOLS.md#2-the-command-line---json-and-follow)
  (experimental): `--json` on commands, and `wavescribe follow` for the live feed.

**Running it**

- [A Mac app](macos/MAC_APP.md) *(tester build)*: the page in its own window and an icon in the
  menu bar that keeps listening when the window is closed, with the Mac's notifications, menus
  and shortcuts, and the `wavescribe` command inside; no Terminal, Homebrew or Python needed.
  It isn't signed by a registered developer, so macOS asks once before the first open.
- [Models downloaded once](docs/GETTING_STARTED.md#3-download-the-models) from their publishers,
  with `wavescribe models fetch` or on the page, which offers what your choices need: no
  translation model until you choose a language to translate into.
- [Models chosen for your Mac](docs/MODELS.md#will-it-fit-settings--languages): `wavescribe models plan`
  recommends, job by job, models that fit your Mac together, offers a stronger one where there
  is room, and says of each why, its size, the memory it needs and whether we tested it.
- [Downloads you can follow and stop](docs/GETTING_STARTED.md#3-download-the-models) on the page:
  size and free space before you start, then progress, speed and time left; Stop keeps what came,
  and Continue goes on from there, also after a restart. A model whose files were damaged or
  deleted since counts as not downloaded, and Download fetches again only what is missing.
- [Models removed again](docs/GETTING_STARTED.md#removing-wavescribe) to free the disk, on
  the page or with `wavescribe models remove`: it asks first with the room it frees, and refuses
  a model a running station uses.
- [Each model in plain words](docs/MODELS.md#will-it-fit-settings--languages) under Settings →
  Languages: what it does, its size and whether it fits this Mac, with its measurements, licence and
  source under Details; the page can search for more online.
- [Models and their attribution](docs/LICENSING.md#disclosure-to-users) in the Terminal:
  `wavescribe models list` shows licences and what is installed, `models credits` the attribution.
- [A model with terms to accept](docs/MODELS.md#opt-in-and-restricted-models) is used only once you
  accept them: `wavescribe models accept`.
- [A model of your own](docs/MODELS.md#bring-your-own-model), through `config/models.local.toml`.
- [A background service](docs/GETTING_STARTED.md#11-keep-it-running) on macOS (launchd) that starts
  at login and restarts after a crash, with its log kept to about 20 MB: `wavescribe service`.
- [Run from any folder](docs/GETTING_STARTED.md#10-what-wavescribe-keeps-and-why): `--home` or
  `WAVESCRIBE_HOME` names the folder that keeps settings and data.
- [A self-check](docs/GETTING_STARTED.md#troubleshooting) of tools, models, receivers, disk,
  settings and voices: `wavescribe doctor`.
- [A check of one receiver's setup](docs/GETTING_STARTED.md#check-a-receivers-setup), from its
  USB cable to its antenna, stopping at what is wrong with what to try (deaf and why, overloaded,
  its own interference, a shared antenna): **Check it** in My setup, or
  `wavescribe doctor --receiver a`.
- [A Health page](docs/GETTING_STARTED.md#health): memory (in use, the most since
  start, the models' cache), processor, battery and disk, and how far behind each station is.
- [Pause listening](docs/GETTING_STARTED.md#11-keep-it-running) in the lamp's menu, or with
  `wavescribe pause`: every station and receiver stops until Resume (`wavescribe resume`) starts
  them again; the models stay loaded, and reading and search go on.
- [Gives way when the Mac can't keep up](docs/GETTING_STARTED.md#11-keep-it-running): writing
  never waits for translation; the least important station's translation pauses while the Mac
  catches up and resumes by itself, its lines marked *no translation*, and Health says which.
- [Translates stored text afterwards](docs/GETTING_STARTED.md#11-keep-it-running) when you ask,
  from the station's column or `stations translate`: lines written down without a translation,
  behind live work, marked as translated later.
- [Reconnects by itself](docs/GETTING_STARTED.md#troubleshooting) when an internet stream comes
  back, and [starts a receiver's stations again](docs/HARDWARE.md#limits-today) when it is plugged
  back in.
- [Starts beside a damaged file](docs/GETTING_STARTED.md#troubleshooting): a mistake in a
  file you edit is named by its line and left for you to correct, while the rest starts; a
  file Wavescribe writes is set aside as a dated copy and started afresh, asking again.
- [Keeps listening on a full disk](docs/GETTING_STARTED.md#10-what-wavescribe-keeps-and-why):
  lines are shown and alerts go out, nothing new is kept, the header and Health say what to do,
  and keeping starts again by itself once there is room.
- [Keeps a copy before an upgrade](docs/GETTING_STARTED.md#troubleshooting): what was heard is
  copied as it was (`data/wavescribe.schema-<N>.db`) before a newer version brings it up to
  date, so the version before can be given it back; an older version meeting newer data says
  which version wrote it and changes nothing.
- [Speech models compared](docs/MODELS.md#speech-recognition-chain-default-order) on a recording of
  your own station: `wavescribe record`, then `wavescribe bakeoff`.
- [The guides come with it](docs/FEED.md#the-user-guides): the user guides ship inside
  Wavescribe and its own server serves them, so they read with no internet.
- [A note on each screen](docs/GETTING_STARTED.md#help-and-about), the first time you open it:
  what it is for and the two things worth knowing there; **Not now**, **Don't show again**, and
  again from the question mark's **About this screen**.
- [Short videos beside those notes](docs/COMMANDS.md#wavescribe-guides-videos), when a version
  comes with them: see which are on this Mac, download the rest in one go (checked file by file;
  the only part that goes online) or remove the downloaded copy: `wavescribe guides`.
- **[Local by design](docs/GETTING_STARTED.md#questions)**: every model runs on your Mac; no
  account, no telemetry, nothing sent unless you set it up.
- [The assistant can run elsewhere](docs/MODELS.md#run-a-job-somewhere-else) only if you choose:
  in a model program you already run (Ollama, LM Studio, llama.cpp and others; on this Mac,
  nothing leaves it) or on an online service with your own key, kept in the Keychain. Off this
  Mac, only broadcast radio's words are sent unless you turn on another kind and confirm it.
  Settings → Languages, **Where models run**, or `wavescribe jobs`, sets it up and tests it
  (`jobs online` for the kinds of radio that may go); the header marks when anything leaves
  this Mac, and an answer says where it was made.

Limits: it runs on macOS on Apple Silicon only. With an RTL-SDR receiver it tunes 24 to
1766 MHz, which holds FM broadcast and the VHF and UHF bands, not medium wave or shortwave.
Ideas and requests are welcome as [issues](https://github.com/Kaspler/wavescribe/issues).

## How it works

```
antennas ─► SDR(s) ─► channelizer ─► audio per station
   ─► speech/music gate ─► speech recognition ─► alert rules ─► notify / speak / log / webhooks
                                              └► translation ─► transcript, web page, text feed
```

Internet streams enter at "audio per station". Details are in
[docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## Documentation

| | |
|---|---|
| [Getting started](docs/GETTING_STARTED.md) | Install, stations, reading, search and Ask, alerts, phones, radio receivers, troubleshooting |
| [The Mac app](macos/MAC_APP.md) | Installing and opening the app, the window and the menu bar, notifications, the command line, a newer version, removing it |
| [Commands](docs/COMMANDS.md) | Every `wavescribe` command and its options |
| [Hardware](docs/HARDWARE.md) | Which Mac, what to buy, antennas, connectors, setup |
| [Radio](docs/RADIO.md) | Finding stations, listening by hand, what's kept of each kind of radio, the law |
| [Terms of use](docs/TERMS.md) | What Wavescribe is and isn't, using it lawfully where you are, what you add, no warranty, the licence |
| [Feed and outputs](docs/FEED.md) | The text feed, webhooks, remote stations, using Wavescribe from another program |
| [Agent tools](docs/AGENT_TOOLS.md) | Give your AI agent a radio: the MCP server, JSON output and `follow` (experimental) |
| [API](docs/API.md) | The HTTP API for programs and agents: tokens, every route, refusals, limits, `wavescribe api` |
| [Models](docs/MODELS.md) | The speech and translation models per language |
| [Licensing](docs/LICENSING.md) | The licence of every library, tool and model |
| [Architecture](docs/ARCHITECTURE.md) | How it works inside, and the decisions behind it |
| [Measurements](docs/MEASUREMENTS.md) | Speed, memory and long-run figures |

## Using it responsibly

**Don't rely on it for safety.** Wavescribe is not an emergency alert system and no substitute
for official warnings: sirens, cell broadcast, civil protection, the emergency services. An alert
may come late, be wrong, or not come at all, and a quiet page doesn't mean nothing is happening.
Transcripts and translations are made by machine: check the original before you act on one.

**You are responsible for using Wavescribe lawfully where you are.** Laws on receiving radio
differ by country and by kind of radio. Broadcast radio is meant for the public; transcripts and
recordings are for your personal use, and broadcasts are copyrighted. Internet streams also come
with their broadcaster's terms of use, which can limit where and how they may be played. Other
radio (aircraft, ships, walkie-talkies) isn't meant for the public: in some countries even
listening to it is against the law, and in more, so is recording it or passing it on. Wavescribe
asks, once for each kind, before it listens to such radio, before it keeps what's said on it for
longer than its default and before any of it leaves the Mac, alerts included (only you can say whether you may there), and keeps
little of it by default; you set what is kept. Of walkie-talkies and other private radio it keeps
nothing by default, not even where one was heard: what scans and receivers find of it is shown
while Wavescribe runs and gone when it stops. It only receives: it cannot transmit, and it has
no digital decoder.

[The law where you are](docs/RADIO.md#the-law-where-you-are) has the details. This is not legal
advice. Wavescribe is provided "as is", without warranty of any kind (Apache License 2.0,
sections 7 and 8).

## Contributing

Issues and pull requests are welcome: see [CONTRIBUTING.md](CONTRIBUTING.md). Wavescribe is
written with AI coding tools; if you know radio and something in the signal processing, the band
plan or the hardware guide looks wrong, an issue is the best way to say so. To report a security
problem, see [SECURITY.md](SECURITY.md).

## License

Copyright 2026 Vitali Kaspler. Licensed under the [Apache License 2.0](LICENSE).

The licence covers the code and documentation, not the Wavescribe name or logo (`assets/` and
the page's icons). A modified version you distribute needs its own name and logo; saying it is
based on Wavescribe is fine. Meshtastic® is a registered trademark of Meshtastic LLC.

Models aren't part of Wavescribe and are never shipped with it: you download each one from its
publisher, under its own licence ([docs/LICENSING.md](docs/LICENSING.md)). The built web page
bundles React and Lucide icons; their notices are in
[`src/wavescribe/web/dist/licenses.txt`](src/wavescribe/web/dist/licenses.txt).
