<h1>
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="assets/lockup-on-dark.svg">
    <img alt="Wavescribe" src="assets/lockup-on-light.svg" height="56">
  </picture>
</h1>

**Wavescribe transcribes and translates FM and internet radio on an Apple Silicon Mac, with
local models.** It hears FM and other radio offline through an RTL-SDR receiver, and runs
speech-to-text and translation for several stations at once. When something you care about is
said, such as a road closure, a strike, a water cut or a wildfire, it can raise an alert. There
is no account, and nothing goes online unless you choose it. AI agents and other programs can
read it all too, through an MCP server, the command line or an HTTP API.

![The Wavescribe page on a test setup with made-up stations: the Radio screen looking around the bands and putting what it finds on one scale, the Read screen with two Dutch stations written down in English and a "Roads closed" alert arriving, and a question answered with a line one station said](assets/demo.gif)

*A test setup: the stations are made up and their lines, translations and answers are scripted.*

Early alpha for macOS on Apple Silicon, as a Mac app *(tester build)* or from source.
**[Download](https://github.com/Kaspler/wavescribe/releases)** · [Getting started](docs/GETTING_STARTED.md) · [Website](https://wavescribe.org) · [Docs](#documentation)

**Not a safety system.** Wavescribe can miss an announcement or raise an alert for something
that wasn't said. Never use it as your only source where life, health or property is at stake;
follow official warnings and the emergency services.

## What it does

- **Internet radio and FM.** Stations from a directory or a stream link, and FM through a USB
  RTL-SDR receiver; walkie-talkie, amateur, marine and aviation channels too *(experimental)*.
- **Several stations transcribed at once,** each line a few seconds behind the broadcast, in 25
  European languages with the default model and about 100 with Whisper. Most songs are skipped.
- **Translation into your languages** as it is said, with a model on your Mac. Each reader picks
  the language to read in, with or without the original beside it.
- **What's on the air.** A scan or a look around on the Radio screen finds the signals near you
  and names FM stations from their RDS, with a live waterfall for each receiver.
- **Text and sound kept** for as long as you choose. Any line plays again from its moment, and
  search covers everything heard, in its own words and in translation.
- **Ask and summaries.** An answer to a plain-language question cites the stations and moments it
  rests on; a summary gives a few points from what was said while you were away *(experimental)*.
- **Alerts.** Keyword rules match the station's own words; rules in plain language let the local
  model judge what was said. Alerts go to the page, Mac notifications and spoken alerts, a phone
  through ntfy, a webhook, or a Meshtastic® mesh *(experimental)*.
- **Local models, no account.** Every model runs on your Mac, with no telemetry; nothing is sent
  anywhere unless you set it up, and with a receiver it needs no internet after the downloads.
- **A server with an API.** `wavescribe serve` runs without a screen, or as a background service
  started at login; programs drive it over HTTP, and webhooks send them alerts or every line.
- **Reading on other devices.** Phones, tablets and other computers on the same network read
  and listen along in a browser, read-only and with no login, so only on a network you trust.

[docs/FEATURES.md](docs/FEATURES.md) lists everything it does, one line each.

## Let your AI agent read the radio

AI agents can read, but they can't listen. Point one at a radio receiver and all it gets is a
stream of samples. Wavescribe does the part in between (tuning, demodulating, speech-to-text,
translating, keeping and searching), and the agent gets the lines each station said, search over
everything kept, answers that quote their moments, and alerts it can act on.

- **An MCP server**, `wavescribe mcp`, offers the API's operations as tools. With a `read` token
  an agent searches, asks, summarises and waits for events; a `control` token also lets it run
  stations and receivers.
- **The command line** prints one JSON object per line with `--json`, and `wavescribe follow`
  streams the live feed.
- **An HTTP API**, `/api/v1`, is described in [OpenAPI 3.1](docs/openapi.json), with tokens
  scoped to read, control or admin.
- **Webhooks** push alerts, or every line, as JSON, CAP 1.2 XML or text, and the `/feed/v1` text
  feed can be pulled.

Wavescribe can run on the agent's machine or elsewhere on the network, and a Mac with no screen
can be set up and run from the Terminal or the API. Desktop assistants and coding agents connect
over MCP or the command line; chat bots and home automation take webhooks or call the API.

```sh
$ uv run wavescribe search agua --json | jq -r '.time + "  " + .station.name + "  " + .translations.en'
2026-11-26T20:10:58Z  Radio Example  Water cut tomorrow between nine and one o'clock.
```

A token decides what an agent may read and do. Choices with legal weight, such as accepting the
terms or confirming a kind of radio, need an admin token, which only you make.
[Agent tools](docs/AGENT_TOOLS.md) *(experimental)* has the setup and what reaches the agent's
model, and [the API guide](docs/API.md) every route.

## Who it's for

- **People who don't speak the local language** read the news and announcements in their own.
- **Language learners**, and people keeping up with home, read each line next to its translation.
- **Deaf and hard-of-hearing people** read the radio sentence by sentence, on the Mac or a phone.
  Speech recognition makes mistakes; this is not a certified captioning service.
- **The curious** plug in a receiver and see what is on the air around them.
- **Journalists, researchers, OSINT analysts and media monitors** follow many stations in many
  languages, search them and ask about them.
- **Home automation and chat bots** act on alerts that reach them by webhook.
- **A household** reads along on their phones while one Mac listens.
- **Off the grid, and when the networks go down,** it runs on a receiver with no internet. During
  the power cut of 28 April 2025 in Spain and Portugal, radio was how people learned what was
  going on, in Spanish and Portuguese only.

## Quick start

You need a Mac with Apple Silicon, 16 GB of memory or more, and about 9 GB of free disk (11 GB
from source). Internet radio needs no receiver, so you can try it straight away.

**The Mac app** *(tester build, macOS 15.2 or later)* needs no Terminal, Homebrew or Python.
Download `Wavescribe-<version>.dmg` from [Releases](https://github.com/Kaspler/wavescribe/releases)
and drag it into **Applications**. It isn't signed by a registered developer, so macOS asks once
before the first open; [the Mac app guide](macos/MAC_APP.md#install-it-and-open-it-the-first-time) shows where.

**From source**, with [Homebrew](https://brew.sh):

```sh
git clone https://github.com/Kaspler/wavescribe.git
cd wavescribe
brew install ffmpeg uv librtlsdr        # librtlsdr only for an RTL-SDR receiver
uv sync
uv run wavescribe models fetch          # about 8 GB: half an hour at 35 Mbit/s
uv run wavescribe serve --open          # opens the page: pick stations and read along
```

[Getting started](docs/GETTING_STARTED.md) goes on from there step by step, with languages beyond
the 25 European ones, stations, alerts, phones and a radio receiver.

## Hardware

- **Internet radio** needs only the Mac.
- **One RTL-SDR Blog V4 receiver and its antenna** (about €40–60) give a few FM stations that sit
  close together, and let you find stations and tune anything from 24 to 1766 MHz, which leaves
  out medium wave and shortwave. Wavescribe is tested with the RTL-SDR Blog V4 family.
- **Three receivers behind one antenna and a splitter** (about €150–250) give more stations
  *(experimental)*.

[docs/HARDWARE.md](docs/HARDWARE.md) says which Mac, what to buy, which antenna, how to connect
it, and [which other USB receivers work](docs/HARDWARE.md#what-to-buy).

## How it works

```
antennas ─► SDR(s) ─► channelizer ─► audio per station
   ─► speech/music gate ─► speech recognition ─► alert rules ─► notify / speak / log / webhooks
                                              └► translation ─► transcript, web page, text feed
```

Internet streams enter at "audio per station". Alert rules match the station's own words, before
any translation. What was said is kept in a local SQLite database with full-text search, which
the page, Ask and the API read. Details are in [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## Documentation

| | |
|---|---|
| [Getting started](docs/GETTING_STARTED.md) | Install, stations, reading, search and Ask, alerts, phones, radio receivers, troubleshooting |
| [Features](docs/FEATURES.md) | Everything Wavescribe does, one line each, grouped by what you want to do |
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
for official warnings (sirens, cell broadcast, civil protection, the emergency services). An
alert may come late, be wrong or not come at all, and a quiet page doesn't mean nothing is
happening. Transcripts and translations are made by machine: check the original before you act
on one.

**You are responsible for using Wavescribe lawfully where you are.** Laws on receiving radio differ
by country and by kind of radio. Broadcast radio is meant for the public; transcripts and recordings
are for your personal use, as far as the law where you are allows a private copy, and broadcasts are
copyrighted. Using them for work can need the broadcaster's permission. Internet streams come with
their broadcaster's terms of use, which can limit where and how they may be played. Other radio
(aircraft, ships, walkie-talkies) isn't meant for the public, and in some countries even listening
to it is against the law; in more, so is recording it or passing it on. Wavescribe asks once for
each kind before it listens to such radio, keeps what's said on it longer than its default, or lets
any of it leave the Mac, alerts included; only you can say whether you may there. By default it
keeps little of such radio, and nothing of walkie-talkies and other private radio, not even where
one was heard: what scans and receivers find of it is shown while Wavescribe runs and gone when it
stops. You set what is kept. It only receives (it cannot transmit) and has no digital decoder.

[The law where you are](docs/RADIO.md#the-law-where-you-are) has the details. This is not legal
advice. Wavescribe is provided "as is", without warranty of any kind (Apache License 2.0,
sections 7 and 8).

## Contributing

Issues and pull requests are welcome: see [CONTRIBUTING.md](CONTRIBUTING.md). Wavescribe is
written with AI coding tools; if you know radio and something in the signal processing, the band
plan or the hardware guide looks wrong, an issue is the best way to say so. To report a security problem, see [SECURITY.md](SECURITY.md).

## License

Copyright 2026 Vitali Kaspler. Licensed under the [Apache License 2.0](LICENSE).

The licence covers the code and documentation, not the Wavescribe name or logo (`assets/` and
the page's icons). A modified version you distribute needs its own name and logo; saying it is
based on Wavescribe is fine. Meshtastic® is a registered trademark of Meshtastic LLC. Mac and
macOS are trademarks of Apple Inc., registered in the U.S. and other countries and regions. LoRa
is a trademark of Semtech Corporation. Wavescribe is not affiliated with any of them.

Models aren't part of Wavescribe and are never shipped with it: you download each one from its
publisher, under its own licence ([docs/LICENSING.md](docs/LICENSING.md)). The built web page
bundles React and Lucide icons; their notices are in
[`src/wavescribe/web/dist/licenses.txt`](src/wavescribe/web/dist/licenses.txt). The Mac app also
includes Python, its packages, FFmpeg and the receiver programs; their licences are in the app
(Help → Licences), and the sources of its LGPL and GPL parts are attached to each release.
