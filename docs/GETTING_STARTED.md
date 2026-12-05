# Getting started

This guide takes you from nothing to radio stations transcribed, translated and watched for alerts
on your own computer; for now, that is a Mac with Apple Silicon. It's organised by what you want to
do, not by screen. No radio knowledge is needed. Allow about half an hour, plus the time to download
the models.

> Wavescribe is an early alpha, installed from the Terminal.

- [What you need](#what-you-need)
- [1. Install](#1-install)
- [2. First run](#2-first-run)
- [3. Download the models](#3-download-the-models)
- [4. Choose your stations](#4-choose-your-stations)
- [5. Read along, listen, translate](#5-read-along-listen-translate)
- [6. Search and ask](#6-search-and-ask)
- [7. Get alerts](#7-get-alerts)
- [8. Read along on your phone](#8-read-along-on-your-phone)
- [9. Use a radio receiver (SDR)](#9-use-a-radio-receiver-sdr)
- [10. What Wavescribe keeps, and why](#10-what-wavescribe-keeps-and-why)
- [11. Keep it running](#11-keep-it-running)
- [Troubleshooting](#troubleshooting)
- [Removing Wavescribe](#removing-wavescribe)
- [Questions](#questions)

Every command used here, with all its options, is in [COMMANDS.md](COMMANDS.md).

## What you need

- **A Mac with Apple Silicon** (M1 or later). Intel Macs, Windows and Linux aren't supported.
- **Memory:** 16 GB or more to transcribe and translate. Listening alone needs very little.
  [HARDWARE.md](HARDWARE.md#the-computer) says how many stations fit on which Mac.
- **Disk:** about 11 GB to install: 8 GB of models (9.5 GB with Whisper, for languages the
  default model doesn't cover) and about 2 GB for the program's own environment. Then room
  for what's heard: about 30 MB a day for four busy stations, and up to 2 GB of speech audio by
  default (GB as Finder counts them).
- **Internet during setup**, to download Wavescribe and its models. After that it works
  offline, except for internet radio stations, which need the internet to play.
- **Optional: a radio receiver.** A small USB radio receiver (sold as RTL-SDR) and an antenna (about €40–60) let
  Wavescribe hear FM radio with no internet at all. You can start without one, with internet
  stations.

## 1. Install

**Using the Mac app?** *(tester build, macOS 15.2 or later)* It needs none of the steps below:
[The Mac app](../macos/MAC_APP.md#install-it-and-open-it-the-first-time) says how to install it
and open it the first time. The page then starts with [the first run](#the-first-run), as here.

1. Install [Homebrew](https://brew.sh) if you don't have it: it installs tools on a Mac. Open
   the **Terminal** app and paste the command from its home page.
2. Get Wavescribe: on its GitHub page, **Code → Download ZIP** and unzip it, or `git clone` it.
3. In the Terminal, go into its folder and install what it needs:

   ```sh
   cd wavescribe                        # the folder you unzipped or cloned
   brew install ffmpeg uv librtlsdr     # librtlsdr is only for a radio receiver
   uv sync                              # Python and Wavescribe's libraries, in this folder only
   ```

   **ffmpeg** reads internet radio. **uv** installs the right Python and Wavescribe's
   libraries without touching the rest of your Mac. **librtlsdr** drives an RTL-SDR receiver.
   Already have ffmpeg and uv? Any recent version works.

## 2. First run

```sh
uv run wavescribe serve --open
```

Your browser opens Wavescribe's page at <http://localhost:8765>. It keeps running as long as
this Terminal window does; press **Ctrl-C** there to stop it.

The first time, the page shows the terms of use and then the first run
([below](#the-first-run)). Afterwards, with no station yet, it asks **What do you want to
hear?** and offers two doors:

- **Stations from around the world** opens **Internet**: search the station directory by name,
  country and language, or paste the link to a station's sound, as its website gives it.
- **The radio around you** opens **Radio**: with a small USB radio receiver (sold as "RTL-SDR")
  and its antenna, FM stations and other radio near you, with no internet at all. The door says
  whether a receiver is set up, or how many are plugged in and not in use yet
  ([section 9](#9-use-a-radio-receiver-sdr)).

[Section 4](#4-choose-your-stations) says more about each. Later, **Add a station**, below the
station list, asks the same: "From the internet or from the radio?". A station you add starts at
once (on Internet, untick **Start now** to add it stopped), and **Start** beside a stopped one starts it.
Start alone plays no sound: to hear the station, press **Hear it** at the head of its column.
Until the models are downloaded (next step) a station has no text yet, and its text starts by
itself once they are.
Stations that were running when you stopped Wavescribe start again next time. To start some
from the Terminal, name them: `uv run wavescribe serve <station id> …` (a station's id is
under *Details* on its card, its **⋯**, or in `uv run wavescribe stations list`).

### The first run

A newcomer's first run goes step by step: the terms of use, what you want Wavescribe
for, where you are, the languages, the kinds of radio there, your receivers (each with its
antenna, and what it is for: `uv run wavescribe setup receivers`), the
models, and whether it is ready to work with no internet. On the page it opens by itself after
the terms, only on a home where nothing is set up yet, in up to five pages: **What for**,
**Where you are**, **Downloads** (once you chose something to do), **Receivers** (only for radio
near you) and **Ready**. **Skip this step** skips a page (every page but Ready, the last),
**Skip setup** leaves it all for the app, and Settings → About → **Go through it again** (or
`#/start`) opens it later.
Nothing downloads until you press **Download and continue**. From the Terminal it is
`uv run wavescribe setup` ([COMMANDS.md](COMMANDS.md#wavescribe-setup)); a program uses
`/api/v1/setup` ([API.md](API.md#the-first-run)).
Nothing in it is sent anywhere, and
skipping it (`uv run wavescribe setup skip`) changes nothing: the defaults stay.

- **The terms of use** ([TERMS.md](TERMS.md)): what Wavescribe is and isn't, using it lawfully where
  you are, what you add (models, agents), no warranty, and the licence. Three lines sum them up
  above the full text; you tick that you have read and accept them, and nothing is ticked for you.
  Until you accept them, Wavescribe listens to nothing, downloads no models, fetches no station
  directory or model catalogue and makes no outgoing network call; the page and the terms come from
  the Mac itself. (A Terminal command you point at another Wavescribe with `--url` asks only that
  one, which has its own terms.) On the page the terms come first; **Read them later** opens the
  page without accepting them, and whatever would need them shows them again. They are always under
  Help and in **Settings → About**, which says which version you accepted and when and opens the
  text, with **Save a copy**. In the Terminal, `uv run wavescribe terms` prints them and `uv run
  wavescribe terms accept --version 2` accepts them ([COMMANDS.md](COMMANDS.md#wavescribe-terms));
  the acceptance is kept on this Mac only. Skipping the first run accepts nothing. A changed text
  asks again: what is already running carries on, and a restart resumes it, but nothing new starts
  until you accept.
- **What you want it for**: internet radio as text, FM and medium-wave radio near you, radio
  amateurs, aircraft and boats, translation, alerts on words you choose, summaries and
  questions. Several at once, none chosen for you. They decide which steps show, which downloads
  are recommended, and the screen that opens first. Choosing aircraft and boats confirms
  nothing by itself.
- **Where you are**: you choose the country, found as you type its name, its English name or its
  two-letter code (`uv run wavescribe setup where NZ`); this Mac's time zone and region setting
  may each suggest one, the time zone's first, never applied. The country chooses the band plan
  ([RADIO.md](RADIO.md#band-plans-and-regions)), named under it once chosen (*Radio bands as
  used in …*). Wavescribe has no notes of its own for any country:
  the general ones apply ([The law where you are](RADIO.md#the-law-where-you-are)).
- **The languages**: those on the air, and those you read in. Your own languages (the
  browser's; in the Mac app, the Mac's) are listed first, as a suggestion of order; none is chosen for you. "I don't know yet" is an
  answer: each line's language is then told apart by itself, and choosing the languages later
  makes it faster and more accurate.
- **The models** (`uv run wavescribe setup ready`): one card per model, with its size and what
  it does for you in plain words (*Writes down Spanish and French.*); a model that does several
  jobs is shown and counted once. Unticked, a card says what then doesn't happen. For
  translation, alerts described in your words, and summaries and questions, that switches the
  job off knowingly (`uv run wavescribe setup decline JOB`): ready then says so and what it
  would need. You can want it again later, here (`uv run wavescribe setup decline JOB --undo`). Choosing where
  the assistant runs (Settings → **Languages**, **Where models run**) also wants summaries and
  alerts described in your words again, and downloading a model, on the page or by name
  (`uv run wavescribe models fetch ID`), wants again the jobs that model does. **Other
  models** offers another model for all of a card's jobs, or a choice for each. The speech jobs
  can't be switched off.
- **The kinds of radio** (`uv run wavescribe setup kinds`): each kind in plain words, whether it
  is open, asks you first or can't be read, and what is said of it in many countries (`--json`
  adds its bands and what is kept).
  On the page, for a goal you chose whose radio asks first (aircraft and boats), the card offers
  its sentence to tick, unticked. Leaving it is fine: Wavescribe asks the first time you listen,
  on Radio. Ticked, it can be taken back later, in a band's guide on Radio or in Settings.
- **Your receivers** (`uv run wavescribe setup receivers`), on the **Receivers** page one at a
  time: its antenna (the common kinds in pictures, *The same kind as A*, or a splitter sharing
  A's), with the light showing each band as likely, possible or unlikely with it; what it does
  (looking around, writing your stations, or both: one line, with **Change**); and **Check it**,
  from its USB cable to its antenna. Then the next. Each choice is saved as it is made, as in
  Radio → **My setup** ([RADIO.md](RADIO.md#my-setup)).
- **Ready**: on the page, one row per goal you chose, with a short state:
  "ready", "needs the internet" (internet stations always do), "downloading · 2.5 GB of 5.5 GB"
  with a thin bar, "waiting to download", "same download as …" when two goals wait for one file,
  or what is missing (a receiver, a choice, a download that failed or stopped). The heading says
  **Ready.** when everything you chose works; **Ready to start** while downloads still come,
  with what they bring; **Ready, without …** for what won't come by itself (switched off by
  you, or what this Mac can't run, included), with what to press; **Nothing chosen yet** when
  you chose no goal, with **Back to What for** to choose one. `uv run wavescribe setup ready`
  says the same per goal in a sentence, with the download order. You can start while the
  downloads run: they come in the order that makes something work soonest, and
  `uv run wavescribe setup download` fetches them one after another while you go on. Keep the
  internet on until they finish; after that, everything works with no internet except internet
  stations. **What's on this Mac** (closed) lists what is already here.

### Help and About

The question mark at the top right opens **Help**. On a screen that has a note, it offers two
things: **About this screen**, which opens that screen's note in place, and **Help**. Help starts
with **What each screen is for**:
a line for each screen, opening the part of these guides that tells it, and **Show its note**
where the screen has one. Beside it are the guides themselves, those for starting out first,
read inside the page from this Mac with no internet. A link in the page to a guide opens it
there at its section. **Settings → About** shows which version of the terms you accepted, with
the text; **Go through it again** for the first run; and the licences of the page's own parts.

**Notes on each screen.** The first time you open a screen that has one, a short note says what
it is for and the two things worth knowing there, with **Read the guide**. It counts as seen once
it has been on screen for a second and a half. **Not now** brings it back once, on a later visit;
**Don't show again** hides it for good, and the screen then says where to turn the notes off
everywhere. **About this screen**, under the question mark, opens a screen's note whatever you
chose. In Help, **Notes on each screen** has the switch **Show a screen's note the first time I
open it** and **Show them all again**, and counts the notes you hid. The notes are remembered in
this browser only: another browser or another machine shows them again, and a private window
once per visit. They are each browser's own display, not Wavescribe's settings, so no API or
command covers them.

## 3. Download the models

Speech recognition and translation run on your Mac, with open models you download once from
their publishers. Wavescribe never ships or uploads them.

**On the page:** the gear button at the top right opens **Settings**. Its **Languages** page
lists every model with its licence, its size, and whether it fits this Mac.
**Recommended for your stations** shows what your choices need, and **Download what's
missing** downloads that and no more: a speech model for each language your stations are
written down in (a station you only listen to needs none) and for each language you said at the
first start is spoken on the radio, even before a station speaks it, so a download you skipped or
that failed there can be done here; and the translation model (Qwen3.5
9B, 5.5 GB) once you have chosen a language to translate into, under **Translate into** or for
a station. With **None: keep the original words**, or before you choose, it isn't in the
download: the same page offers it on a line of its own, as optional, since it also writes
summaries, answers questions and reads the alert rules you describe in your own words. Choose a
language later and it joins **Download what's missing** then.

- **Before you click,** each model that isn't downloaded shows its size, and under **Details** the
  free space on its disk. When it won't fit, the page says how much there is to download and how much is free, and
  its Download button stays off until you make room.
- **While it downloads,** its row shows how far it is; **Downloads** shows how much has come, the
  speed, and about how long is left once the speed is measured. Reading's notice shows the same, and a download
  that failed there with its reason and **Retry**.
- **Stop** ends a download and keeps what came. The model's row says how much, as "2.1 of 5.5 GB
  downloaded", also after Wavescribe was quit or the Mac lost power, and **Continue** goes on
  from there; its size is what's left. A file that was cut off and can't be continued is
  mentioned in the row, with its size, and downloads again from its beginning.
- **A model whose files were damaged since** (a file missing or cut short, its download folder
  moved or partly deleted) counts as not downloaded: its row says it isn't whole on this Mac and
  which file, and **Download again** fetches again only what is damaged or missing. In the Terminal, `uv run wavescribe models list` says which and what.
- **Remove…** deletes a downloaded model, or what a stopped download kept. It asks first, in the
  row, with the room it frees. A model that a running station uses, or that the translator has
  loaded, can't be removed: the page names the stations; stop them first. In the Terminal it is
  `uv run wavescribe models remove` with the model's name
  ([Removing Wavescribe](#removing-wavescribe)).
- **The order:** each job uses the first model in its order that is installed and fits this
  Mac; for speech, the first that speaks the station's language (a station can name its own
  under **Edit** on its card). **Earlier in the order**, **Later in the order** and **Leave out
  of the order** change it, and **Add to the order** puts a model back at its end
  ([MODELS.md](MODELS.md#speech-recognition-chain-default-order)).
- **Listen again to lines heard as another language**, under speech recognition: a second
  speech model hears a line marked *heard as …* again and writes it again when it hears the
  station's language. Fewer misheard lines, at the cost of that model's memory while stations
  run ([MODELS.md](MODELS.md)). So, at the first start and in `models plan`, a Whisper model offered
  beside the speech model your stations use counts the two together, and says when they don't fit this Mac and how to have only one.
- **Find more models**, under its fold, searches speech and translation models on Hugging
  Face, and goes online only when you search. Models with no licence,
  or one that excludes the EU, are never offered, nor are models that ask to run a program of
  their own ([MODELS.md](MODELS.md#bring-your-own-model)); one added is pinned to the version
  found, downloads no code and is marked untested ([LICENSING.md](LICENSING.md)).

**Or in the Terminal:**

```sh
uv run wavescribe models fetch
```

Not sure which models suit your Mac? `uv run wavescribe models plan --want translate
--languages es-ES --into en` says, job by job, the model it recommends, a stronger one where
your Mac has room for it, and the others, with why and the size of each, the memory the
recommended ones need together (each model's own with `--json`), and whether we tested it. It downloads nothing.

That's about 8 GB: about four minutes on a fast fibre line, half an hour at 35 Mbit/s and an
hour at 20 Mbit/s. It says the total first and checks that the disk has room before it
downloads anything, and its last line is the command that starts Wavescribe. These models need
no account and no token.

- **To stop it,** press **Ctrl-C**: it stops at once and says which models finished.
- **With no network, or when the download breaks off,** it ends with one sentence that says
  what failed. Nothing is broken: run the same command again. Models that finished are skipped,
  and a model of several files keeps the files that finished. A large file that was cut off
  continues where it stopped; a small one may start again from its beginning.
- **A certificate error** is in [Troubleshooting](#troubleshooting).

| Model | What it does | Size |
|---|---|---|
| Silero VAD | finds where someone is speaking | tiny |
| YAMNet | skips music, so most songs aren't transcribed | tiny |
| Parakeet TDT 0.6B v3 | speech to text; its makers list 25 European languages | 2.3 GB |
| Qwen3.5 9B | translation, alert checks, answers to your questions | 5.5 GB |

For other languages (Arabic, Hebrew, Japanese, Chinese, Hindi and about 70 more), add Whisper:
`uv run wavescribe models fetch whisper-large-v3-turbo` (1.5 GB), or download it under Settings →
**Languages**. [MODELS.md](MODELS.md) lists the models per language.

The assistant (questions, summaries, rules in words) can also run in a model program you
already have, or on an online service with your own key: Settings → **Languages**, **Where
models run** ([MODELS.md](MODELS.md#run-a-job-somewhere-else)). Translation and speech
recognition always run on this Mac.

Every model on the built-in list is freely licensed. Models you add from those found online
may have terms to accept first; the page asks before downloading them. Stations waiting for a model get their text by
themselves when its download finishes.

## 4. Choose your stations

**On the page:** stations come from two places in the header, **Internet** and **Radio**.
**Add a station**, below the station list, asks "From the internet or from the radio?" and opens
the one you choose, as the first screen does while there is no station.

- **Internet** searches thousands of internet stations by name, city or tag, language and
  country ([Radio Browser](https://www.radio-browser.info), a public directory). **Download the
  directory** (about 10 MB) once and it is searched on this Mac, with no connection; tick
  **Search online** to ask the directory itself. Until a copy is downloaded, the search goes
  online and says so.
- **Hear it**, beside a station on Internet, plays it before you add it, in any browser.
  Nothing is written down and it isn't a station until you press **Add as a station**. It stops a few
  seconds after you stop listening, and two play at most: a third takes the place of an older
  one, first of one nobody listens to. When an address doesn't play, it says why.
- **Paste a link**, on Internet, takes the link to a station's sound (its stream address) or an
  `.m3u` or `.pls` playlist, and tells them apart by itself. **Check** tries it and says whether
  it plays; a playlist lists its stations, each with **Hear it** and **Add as a station**.
- **Other ways**, under Paste a link, has **Another Wavescribe**: a station that another machine
  transcribes ([FEED.md](FEED.md)).
- **Radio** is what your receiver finds; see [section 9](#9-use-a-radio-receiver-sdr).

**Add as a station** asks what Wavescribe does with the station, its name, the **Language spoken** and the
languages to translate it into. Both language and mode are changed later under **Edit** on the
station's card: the ⋯ at the head of its column, or beside it in the station list. When you
don't know the language, or a station switches between several, tick **Detect it**: language
`auto` has Whisper tell each line's; it needs a Whisper model and is slower than a station in
one known language. **Mostly these languages**, under it, narrows it to the few the station
speaks (optional: empty, any language the model tells apart). The modes:

- **Sound only:** you can play it; nothing is written down and no model is needed.
- **Transcribe:** written down and checked for alerts.
- **Transcribe and translate:** also translated into the languages under **Translate into**, as
  it speaks.

It starts on **Transcribe and translate**, or on **Transcribe** when your languages are **None**:
**Sound only** is only ever your choice. When a model it needs isn't downloaded yet, a line under
the choice says what it waits for, such as "Its words appear once the speech model has
downloaded: 2.3 GB, started when you add it." Adding it starts those downloads and never waits for
them; the station's words appear once they are done.

A station that already speaks your language isn't translated.

**Your languages, asked once:** the first station you add asks which languages to read in.
They become this Wavescribe's languages: any station that names none is translated into them,
and summaries and the reasons an alert rule gives are written in the first. **None** keeps the
stations' own words. Change them under Settings → **Languages**. Until you choose,
nothing picks a language for you: stations keep their own words, and a summary asks which
language to write in.

Two more settings:

- A station's card → **Edit** → *Advanced* → **Transcribe first when busy** (the same field in
  *Add as a station*; `priority` in the stations file): a number from 1, 5 when you set none. When the Mac falls behind, stations
  with lower numbers are written down and translated first, and the station with the highest
  number is the first whose translation pauses ([section 11](#11-keep-it-running)).
- Settings → **Languages** → **Translate into** shows, under your languages, how many stations
  are translated into each language, and names the stations with languages of their own:
  changing yours leaves those as they are. Each name opens its card at **Edit**, where **Use your
  languages** makes it follow yours again; a card says *follows your languages* or *its own
  languages*. Every further language costs time on each line.

**A ready-made world list:** 17 public broadcasters' news stations in eight languages, chosen
for slow connections. Add it to the running Wavescribe from the Terminal; its stations are
added stopped, and you start the ones you want on the page:

```sh
uv run wavescribe stations add --list world --translate fr
```

`--translate` gives the languages to read them in (`none`: their own words). Without it, they
take the languages chosen for this Wavescribe, and while none is chosen the command asks for
`--translate` rather than pick one ([`stations add`](COMMANDS.md#wavescribe-stations-add)).
To try the list on its own instead, `uv run wavescribe serve --config
config/stations.world.example.toml --open`; its stations take the chosen languages too, and are
listed stopped: start the ones you want.

**From a file:** copy `config/stations.example.toml` to `config/stations.toml` and edit it. It
holds one public broadcaster from each of five countries, each in its own language, and its
comments describe the common fields. One country's lists are beside it, and are added
like the world list: `--list ch` (Switzerland), `es` (Spain) and `pt` (Portugal).
What you change on the page is saved separately, in `config/ui.toml`, so your file is never
rewritten. A file's stations are listed stopped the first time: press **Start**, or name them
after the command (`uv run wavescribe serve <station id> …`); from then on, those running when
Wavescribe stops start again.

### A radio of your own *(experimental)*

A radio you have can be a station, heard through one of this computer's sound inputs: a cable
from its headphone socket into a USB sound card or a line in, or the radio held near the
microphone. It is new, and so far checked without a real radio, sound card or microphone:
what follows is what Wavescribe does, and what the system itself shows or asks may differ.

On the page, **Radio → Add a receiver → A radio of your own** (or, on the first screen, **No
receiver? Plug in a radio you own.** under the Radio door) lists this computer's sound inputs by
name, each with how it is guessed to come in: a cable or the microphone. Choose one, give the
kind of radio it hears, its language and what to do with it, then **Test the sound**: it
listens for 10 seconds and says how loud it is, on the station list's scale, with what to do,
and the words it heard, in the language chosen in the form, where speech can be written down.
While listening is paused it tests nothing and says so: resume first.
**Add as a station** never waits for a test: one not tested since the page was opened says so.
An input taken as the microphone while unsure offers **This is a cable from a radio**,
unticked; one that sounds like a microphone is added as one, and then offers an admin, on this
computer, to count it as a cable, unticked, saying what that means.

Once added, it is a chip on Radio after the receivers, with its lamp: amber when its input is
unplugged or the computer hasn't been allowed to record. Its row says the kind of radio, how it
comes in and what is done with it; while it runs, its live level and the last words heard;
stopped, what a test since the page was opened found, or **Not tested yet**, with **Test the
sound** (never while its input is unplugged); and
**Settings** and **Start** or **Stop**.

In its **Settings**, under **Kind of radio**, a microphone has **Let what it writes down leave
this Mac**: off until an admin, on this computer, turns it on; anywhere else the page says what
it is and who can change it. An input you may say is a cable offers **This is a cable from a
radio** there too, and one that sounds like a microphone offers an admin **Count it as a
cable**, unticked, and once counted, **Count it as a microphone again**. Only an admin, on this
computer, sees these steps and Test the sound on its row; while its input is unplugged, the
cable steps wait: plug it in to change them.

From the Terminal, list the inputs, and test one:

```sh
uv run wavescribe inputs
uv run wavescribe inputs test usb-audio-device
```

The test listens for 10 seconds and says how loud it is: nothing is coming in, very quiet (words
may be missed), good, or too loud (the sound breaks up). It also writes down what was said, in
the language of the station on that input, or the one you give
(`uv run wavescribe inputs test usb-audio-device --language es`), so you can tell whether
the words come through; when nothing was understood, or no speech model for that language is
ready, it says so and what to do. Nothing it heard is kept: not the sound, not the words. Turn
the radio's volume until it says good and the words make sense, then add it:

```sh
uv run wavescribe stations add --input "USB Audio Device" --via cable --name "Kitchen radio" --language es
```

- **Cable or microphone** is a guess, and when unsure it is the microphone, whose words stay
  on this computer: only an input named Line In or Line Input counts as a cable without you
  saying so. A station taken as a microphone that way says so as it is added: "Taken as a
  microphone, so what it hears stays on this Mac; if it's a cable from a radio, say so with
  `uv run wavescribe stations via <station id> cable`." Adding from the Terminal or the API,
  `--via cable` or `--via microphone` says which, and `stations via` says it for a station
  already added; but one that sounds like a microphone
  stays one, since it hears the room: an admin counts it as a cable with `uv run wavescribe
  stations microphone <station id> cable`, and is told what that means. In the stations file,
  `via = "cable"` is taken as you wrote it.
- **A microphone's sound is never kept or played**, only its words, so its station has no
  Hear it: the radio is in the room already. A cable's sound is kept, and played, as any
  station's is. In Read's station list, a small mark after its name says which it is: a cable
  or a microphone.
- **What a microphone writes down stays on this computer.** The microphone hears the room too:
  what people say near it would go out with the radio. While one listens, the page's header
  says **Microphone on**, on every page (a phone shows its icon). Its lines and alerts are kept and shown
  here as its kind of radio's are, but other computers, the feed, webhooks, pushes, a model
  that runs elsewhere and tokens get nothing of it: not its words, alerts or level, nor that it
  runs (an admin token used on this computer reads it, as the page does, and only they start,
  stop or change it), until you let it out: `uv run wavescribe stations microphone <station id> out` (`here` keeps it
  here again). Given another input, it stays here again until you let it out. A cable's words
  go where its kind of radio's go.
- **Plugged in or not**, the station is added. Unplugged, it says so, looks for it again every
  few seconds, and starts again by itself once the input is back, found by its name.
- **One input is one station.** Several inputs can each be a station at the same time.
- **Its name is yours to give** (`--name`). Without one it is called by what it is
  (Microphone, Radio by cable), never by the input's name: that says what is plugged into your
  computer, so only the page here and admin tokens used on this computer are told it.
- **The kind of radio** it hears is broadcast unless `--kind` says otherwise, and
  `uv run wavescribe stations kind <station id> amateur` corrects it later; what was kept
  already keeps the kind it was kept as. A kind that asks you to confirm first, as private
  radio does, asks once for that kind
  ([What Wavescribe asks you, once per kind](RADIO.md#what-wavescribe-asks-you-once-per-kind)).

On a Mac, macOS decides whether Wavescribe may use the microphone (every sound input counts,
a USB sound card's too), and asks you once. In the Mac app, the app asks it itself when
something needs the answer: when you test the sound, or when a station on an input starts for
the first time. The app comes to the front for it. While the question waits, a station on an
input says it waits for the Mac's question. After a no, it says how to allow it: System
Settings → Privacy & Security → Microphone. Started from the Terminal, macOS asks about the
Terminal instead; when nobody has answered for half a minute, the station says the question
can't be shown where Wavescribe runs, and to start listening from the Mac app instead.

**As the background service** (`uv run wavescribe service install`), Wavescribe has no window,
so macOS can't show its question there. Until the question is answered, a station on an input
records nothing and says so at once, and a test of the sound is refused with the same words:
run Wavescribe from the Mac app rather than as a service, and answer the question there. What
macOS shows, whether it lets the service record
after you answer in the app, and whether a new version asks again haven't been checked on a
real Mac yet.

## 5. Read along, listen, translate

- **The station list** (left) shows each station's state with a lamp. **Start** starts a
  stopped one.
  Choose a station to read only that one, or **All live** (key `0`) for the running stations
  side by side: one column each, as many as fit, four at most; when not all fit, **Show
  all** lays every one out side by side, to scroll across. **Edit list** chooses which
  stations this device shows.
- **A short menu** opens on a station, a line of the transcript, a caught alert or a row of
  Internet with a secondary click (or Ctrl-click, or Shift+F10 or the menu key from the
  keyboard). It repeats the actions in sight there: a station's card; for a line, **Play from
  here** (where its sound is kept), **Show on the dial** (a line heard on the radio: Radio opens
  at its frequency, with what happened around that moment when it is within the last week;
  nothing plays or moves), **Copy the line**, **Copy the translation** and **Copy with time and
  station**; for an Internet row, Hear it, Add as a station…, Details and copying its name or
  address. Selected text and text fields keep the Mac's own menu.
- **Hear it** at the head of a station's column plays it; for a station that is off, it starts
  it first, as sound only (**Start** writes it down). **Now playing**, at the foot of every page
  while something plays, names it, with Stop, mute and one volume for all. Where a station has
  no sound to play, the page says why at once (it isn't on, or it waits for a receiver, and
  why); a connection that drops is tried again a few times, each wait longer, before it says so.
- **Earlier**, beside **Live** in the bar above the columns, reads what the stations said
  before, around a moment you choose ([Earlier](#earlier)).
- **The transcript** shows what was said, with its translation. Until a line's translation
  arrives, its words as heard are shown in grey. A line that isn't translated into the language
  you read in keeps its own words, with a small label naming their language.
- **A line with no translation** keeps its own words only. Most often the Mac was too busy:
  its station's translation was paused while the Mac caught up ([section 11](#11-keep-it-running)),
  or the line waited too long. Nothing translates such a line later by itself; you can have
  them translated afterwards ([section 11](#11-keep-it-running)). It can also be a line the
  local model couldn't translate:
  speech recognised so badly that the model said so, or answered with a comment about the text
  ("the meaning is unclear…") instead of a translation. Such a reply is never shown as what the
  station said; the line is kept with a note of why, which the feed carries as the flag
  `untranslated:<language>:<why>` (`busy`, `no_model`, `declined`, `remark`, `too_long`,
  `empty` or `failed`). On
  the page such a line starts with the label **"no translation"**, like "heard as …"; hovering
  over, focusing or tapping it says why. A
  note the model added in brackets ("[missing word]", "(possibly a recognition error)") is taken
  out of a translation that is otherwise kept. Comments are recognised by their shape in any
  language, and by their wording only in German, English, Spanish, French, Portuguese and
  Ukrainian.
- **"heard as …"** before a line means the speech recognition wrote it in another language
  than the station's: someone may really have spoken that language (a guest, a clip, a song),
  or the recognition slipped and the words may be wrong. It can't tell which, so read such
  lines with care; hovering over or focusing the label says the same.
- **"weak signal"** before a line means it came from an FM station on your receiver that was
  only just above the noise: its audio was full of hiss, and the speech recognition may have
  guessed some of its words (plausible sentences, wrong words). Wavescribe keeps such lines,
  since a weak station may be the only one on the air, but it never raises an alert above low
  for them (the alert says "weak signal: capped at low"), and summaries and Ask leave them out
  and say how many. The label shows once at the start of a run of such lines. A better antenna,
  or the antenna higher up, is what makes it go away. Internet stations, walkie-talkies and
  airband never get it: they aren't broadcast FM, or have a squelch that keeps noise out.
- **When no new line is coming**, the foot of the column says why and since when, in place of
  the next line: *Music is playing, and music is skipped* (songs are never written down), *No
  speech since …* for silence or music without a voice, or that nothing was written down since
  a time while a voice is heard (singing and jingles are left out). The text goes on by itself
  when speech does. A station just added that starts with music says so, and that the text
  starts when someone speaks: nothing is wrong. Its first spoken line stays grey, as heard, while
  the translation model loads (hovering it says *Translating into …*), which can take a minute
  the first time. While music plays or nobody speaks, the lamp in the station list is a ring.
- **A stream that can't be reached** says so in its column (*This station's stream can't be
  reached. Wavescribe keeps trying.*) with when it was last heard; **Details** under it has
  the stream's own error and when the next try is. *Waiting for speech…* appears only while
  the station is being heard.
- **What an FM station sends about itself** shows quietly under its column's head: what is on
  now (a song's title and artist, or its radiotext), *Traffic announcement now* while it flags
  one, and its programme type; the other frequencies it is on and its clock are behind a small
  disclosure. It is the station's own text, shown as text
  ([RADIO.md](RADIO.md#what-an-fm-station-sends-about-itself-rds)).
- **Click a time** to hear that moment again, while its sound is kept (a week for broadcast by
  default, and of other radio only if you choose to keep it: [section 10](#10-what-wavescribe-keeps-and-why)).
- **Radio that talks now and then** reads the same way. A band you watch (walkie-talkies, an
  amateur band; [RADIO.md](RADIO.md#catching-radio-that-only-talks-now-and-then)) is a row in the
  list with its own column, and each stretch of talk in it starts with the channel it was heard
  on, such as *446.03125 MHz · Walkie-talkies, channel 3*. **Caught on the air** is what was
  caught without being added as a station (a watch run in the Terminal, or one deleted since),
  each stretch with its frequency and band. It holds open radio (broadcast, amateur, aircraft
  and ships), and walkie-talkies and other private radio once you confirm you may keep its words
  and give them some days under *What's kept* (by default nothing of it is kept); never digital
  radio, which gives no words. While it is empty it says
  which. On the Wavescribe machine it is Radio → **Caught**: once something is in it, a
  line below the running stations says how much was caught today and leads there. On a phone or
  another computer it is a row below the stations, read as a column, with only what may leave
  this Mac.
- **The Aa button**, in the bar above the columns, sets which language you **read in**, the
  text size, and whether the original is shown under the translation. How the page looks is
  Settings → **Display** ([Display](#display)).
- **The ⋯ button**, at the head of a station's column or beside it in the station list, opens the
  station's card: **Hear it**, and **Start** while it is stopped (Start leads there, as at the
  head of its column: Hear it plays it without writing it down, Start writes it down), what is
  kept of it, its languages, **What are they talking about now?**, **Summary of this station…**, **Show only this station**, *Details* with every technical
  field, **Copy its name** and **Copy its address**, **Edit** (its name, mode, languages and
  models, **Switch off**, and **Delete…** for one added on the page), and **Stop the station**,
  which stops it for everyone reading this Wavescribe.
- **In the Terminal, without the page:** `uv run wavescribe listen <station id> …` prints the
  same lines as they come, each translation under its original, until you press Ctrl-C.

**Keyboard shortcuts** (`?` lists them on the page):

| Key | What it does |
|---|---|
| `/`, or `⌘K` | Search or ask |
| `1`–`9` | Read a live station, in the list's order |
| `Shift` + `1`–`9` | Add it as a further column, or take its column away |
| `0` | All live stations |
| `A` | Show or hide the alerts |
| `Esc` | Close search, Ask or Settings, and the alerts where they open over the page (`A` closes them on a wide window) |
| `?` | The list of shortcuts |

On Radio's map (section 9), while a receiver's window has the focus:

| Key | What it does |
|---|---|
| `↑` `↓` | Move that receiver, half a window |
| `PgUp` `PgDn` | Move it band by band |
| `1`–`9` | Go to a frequency, starting with that digit |
| `Shift` + `↑` or `↓` | Move what you hear, while something plays |
| `⌥` + `↑` or `↓` | The next signal that way, while something plays by hand |
| `+` `−` | Zoom the scale in or out; while a close-up is open, the close-up |
| `0` | The whole scale; while a close-up is open, its receiver's whole window |

While a frequency is heard by hand (Selected's **Details**), the arrow keys step it, as on a
radio, and what plays goes with it:

| Key | What it does |
|---|---|
| `→` | Step the frequency up |
| `←` | Step it down |
| `Shift` with them | Ten steps at once |
| `⌥` with them | The next signal that way |

A text field, a slider, a list and a dialog keep the arrow keys
([RADIO.md](RADIO.md#listening-by-hand)).

### Earlier

**Earlier** (`#/earlier`), beside **Live** in the bar above the columns, goes to a moment and
shows what the stations in view said around it. The line at the top says how long text and the
sound of speech are kept; on the Wavescribe machine, **Change it** beside it opens Settings →
**Storage and privacy**.

- **The day:** *Today*, *Yesterday* and the other recent days the stations have text on, one
  button each; an older day from the date field beside them.
- **The time:** a part of the day (**Morning**, **Afternoon**, **Evening** or **Night**), a time
  typed in the box, or the slider across the day. The day's alerts are marks on the slider, in
  their severity's colour: pressing one goes to the moment it was raised.
- **The columns:** each station in view, around that moment, as many as fit side by side; when
  not all fit, the buttons above them choose which comes first. A line's time in the margin
  plays what was said once its sound is written, a moment after the line comes, and while
  it is kept.
- **Kept from before**, beside the columns: the latest summaries (asked for, or on a schedule),
  each opening in the summary panel, and the latest alerts, each going to its moment. They are
  not only those of the moment shown. Below them, **Along the way** lists small milestones in
  finding stations, kept even after old text is deleted ([RADIO.md](RADIO.md#achievements)).

With no station yet, or nothing written down for the stations in view, it says so.

### Display

Settings → **Display** sets how the page looks on this device: **Theme** (*Auto*, following the
Mac's or the phone's light or dark setting, *Light* or *Dark*), the **Look** (Chart, the default,
Warm or Carbon: the page's colours) and the **Waterfall**'s colours on the Radio page (Sea or
Warm; each look starts with its own). The choices are kept in this browser, so every device, the
Wavescribe machine and each phone or computer reading along, chooses its own. The reading
choices (the language you read in, the text size, the original under the translation) are under
**Aa** in Read, and which stations a device shows is **Edit list** in the station list.

## 6. Search and ask

Type in the field at the top (**Search or ask**):

- **Search** finds words in everything kept, in the original and in the translations, in any
  language and with or without accents. A word is found at the start of a word, so *flood*
  finds *floods* and *flooding* but *eau* doesn't find *niveau*; put a `*` in front (`*eau`) to
  find it anywhere inside words. Put words in double quotes to find them as a phrase, in that
  order: `"boil water"` finds *boil water notice* but not *water to boil*. In languages written
  without spaces (Chinese, Japanese, Thai) every word is found anywhere. Click a result to read
  around it or hear it.
- **Ask** answers a question in plain language from what was said, such as *"what did they say
  about the trains this morning?"*. The answer comes in the language you asked in, with the
  stations and times it's based on, which you can play while their sound is kept. It takes from
  a few seconds to about a minute (when the model has to load first, Ask says so while it
  waits), and needs the Qwen3.5 model. Without it, Ask says so under its field and, on the
  Wavescribe machine, offers to download it right there (its size, its licence first where it
  asks, then the download's progress); Ask and Summary work as soon as it's downloaded, without
  a restart. Other devices only say it's missing.
- **One field for both:** Enter searches; `⌘Enter` (or the second line of the list under the
  field) asks. Ask opens with a few example questions to start from.
- **Follow-up questions** ("and in the afternoon?") are understood: Ask keeps the last two
  questions and answers of this conversation in mind. **New conversation** starts afresh, and
  closing the page ends it.
- **An answer has 3 minutes.** One still being written then stops where it is, and closing the
  page stops it at once, so the model goes back to translating instead of writing an answer
  nobody reads. Ask says which happened: the answer was stopped, or the model was busy with
  other work the whole time.

The answers come only from what your stations said. If they didn't cover something, Ask says
so rather than guessing, but check the quoted moments before acting on an answer. Lines marked
*weak signal* are left out, and the line under the question says how many.

**What did I miss?** When you've been away, a summary (a *digest*) gives a few points the local
model picked out of what was said, each with the station that said it and the moments it rests
on. Digests are experimental: a point can still run two stories together, add a detail no one
said or cite the wrong moment, so read its moments before you rely on it.

On the page, press **Summary** at the top of Read and choose how far back: the last 15 minutes,
the last hour, since a time (or between two), last night (by day, on the Wavescribe machine), or
since you last looked when this browser knows. It covers every running station in your list,
whether or not its column is on screen ("2 of 3 stations fit side by side" changes nothing);
**Choose stations** in the same menu leaves some out until the page is loaded again, and the
summary names the stations it covers. A column's **⋯** menu asks for that station alone, or
*What are they talking about now?* in a line under its name. While one is being made, the panel says
where it stands: waiting for its turn behind other summaries, waiting behind the model's other work
(live translation, alerts…) with about when its turn comes, or writing, part 2 of 3. When the model
is busy, **Try again at …** names the second from which the button works. The points come beside the
columns (on a phone, in their place); press a point's time to read that line in the transcript.
**Cancel** stops one being written, on the server too, and so does leaving the page. On the
Wavescribe machine, **Read it aloud** under a summary has the Mac read it and **Stop** ends that;
*Read it aloud on this Mac when it's ready* reads one as soon as it is written.

From the command line, with Wavescribe running, in another Terminal window:

```sh
uv run wavescribe digest                                    # stations heard in the last hour
uv run wavescribe digest --stations radio-example,example-fm --since 14:30 --language en
uv run wavescribe digest --now --stations example-fm        # what is Example FM on about right now?
uv run wavescribe digest --url http://localhost:8790        # serve was started with --port 8790
```

A summary is written in the first of your languages. Until you choose a language, the command
needs `--language`, and without it says so and writes nothing.

The command asks the `wavescribe serve` running in the same Wavescribe folder, whatever its port;
with none running there, the one at `http://localhost:8765`. `--url` asks another one, such as a
`serve` started with `--port 8790` from another folder.

```
Radio Example, Example FM, 14:30-16:00
Written by the local model from 140 of 512 lines, spread evenly between 14:30 and 16:00; it can miss things or get them wrong.

! high 15:12 Radio Example: Water cut tomorrow between nine and one o'clock

- Radio Example: Water will be cut tomorrow morning in the town centre for repairs. [1, 2]
- Example FM: The bus drivers' strike goes ahead on Thursday. [3, 4]

[1] Radio Example 15:12  Water cut tomorrow between nine and one o'clock.
…
```

The local model writes it in the language you ask for (by default, the first of your
languages) from what was said, leaving out songs, station idents and repeats, and lines
heard through hiss on a weak FM station, which it counts ("12 weak-signal lines left out"). When
there is more than it can take it reads an even sample of each station, from the start of the time
to its end, and the second line says so ("140 of 512 lines, spread evenly", or "a sample: 252
of 259,200 lines" when it is thin). A small model asked about a long stretch at once writes
about what it reads first, so a digest asks about it a part at a time (three parts for a busy
station) and then chooses the points that matter most, the latest first when two matter as
much. What it doesn't choose stays out, so a digest can have fewer than five points. The model
is told to leave out advertising, sponsorship and a station's promotion of
itself (its programmes, trailers, jingles, contests, its events), and to say that nothing
stood out when that is all there was, and again when it chooses the points. It doesn't always
listen when it reads an ad break, and nothing checks it, so an advert can still slip in.
The alerts announced in that time (notified or spoken, not only logged)
come first, each once, in the words they were announced in. A point the model gave without the
moments it rests on isn't shown, nor one that shares no word with the moments it cites, nor
one with a name or a number that none of the moments it shows says, in any of their
languages: "funded by" two companies no moment names, or "above 2.9%" when the moments say
2.8 ("2,9" and "2.9" are the same number). These checks are cheap and catch a point that
cites another story or adds a name or a figure. They don't catch a detail taken from another
story told in the same moment, a relation turned round ("after blocking the reform" when it
was his opponents who blocked it), or a number written in words ("three" isn't checked).
In a language that writes its nouns with a capital, such as German, only acronyms (EU) count
as names; a name whose spelling changes when it is inflected can make a good point be left
out. A point shows three of its moments at most: those that say its names and numbers first,
then those that share words with it, spread over all it cited. A watch ([RADIO.md](RADIO.md), *Catching radio that only talks now and then*) is in a
digest only when you name it with `--stations`: its lines are short, from many speakers on many
channels.

`--since` takes a time of day, today's, or yesterday's when it is still to come: at 00:15,
`--since 23:30` is the last three quarters of an hour, and at 02:43, `--since 02:50` is nearly a
day. The first line then says so: "yesterday 02:50 to today 02:43".

With no points, the digest says why in Wavescribe's own words: nothing was said, or nothing
said was written down because the station played music (a voice over a song goes with it);
only music, idents and repeats were written down; a station keeps no text (walkie-talkies,
digital voice) or isn't running; nothing stood out in the lines it read (only advertising and
the station's own promotion, say); or the model's reply
cited nothing it read, or nothing that backs its points, words, names and numbers. When nothing was heard for part
of the time asked for, it says that too ("Nothing was heard between 16:50 and 17:05", or
"before 14:55"). It goes by what was written down, from any of your stations, not by when
Wavescribe was last started: after a restart, a digest still reads what was heard before it.
A station that plays music while another talks leaves no such gap, and a stretch has to last
longer than your stations are known to go quiet: ten minutes at least, half an hour for a
station it has heard little of. A restart of a few minutes isn't mentioned.

It needs the Qwen3.5 model; without it, **Summary** says so and points to Settings →
**Languages**, where it is offered. The model does one thing at a time and is
shared: alerts on their way and questions come first, then live translation, then a digest, then the rules you
described in your own words ([section 7](#7-get-alerts)). A digest of busy stations is up to
ten calls to the model, one after another (a short or quiet stretch is fewer, `--now` is
usually one), and lines are translated between them. So how long it takes depends on how
much was said, how fast the Mac is and how much the stations are talking right now: a few
minutes for a full one, from a few seconds to a minute for `--now`. A rule in your own words
doesn't stop it: the model reads the stations' recent speech for the rule between a digest's
calls, a minute or so later than usual, and skips none of it. When translation is running
behind, a digest waits up to two minutes for it and then takes turns with it. While two
digests are being made, the next ones wait in line (four at most). One that isn't made
within ten minutes says what kept the model busy, by name (the stations being translated,
the alert rule), and when to try again; asked for again then, it no longer waits behind
them. `--speak` also reads its points aloud, in
the voice your spoken alerts use for that language ([section 7](#7-get-alerts)): it opens by
saying that this is a Wavescribe summary written by the local model, and an alert stops it at
once. One that comes while an alert is being spoken waits for it to end (a minute at most;
after that it is only shown).

Like alerts, a digest is a help, not a warning system: it comes from a small model reading
speech recognition, so it can miss things or get a name or a number wrong, and one without
points doesn't mean that nothing happened. The numbers in brackets are the moments listed under
it, worth reading before you act on a point.

## 7. Get alerts

Alerts tell you when something you asked to hear about is said. Rules run on what was said in
the station's own language, never on the translation, so a poor translation can't hide an
alert.

Alerts are a help, not a warning system: one can be missed, come late or be raised for
something that wasn't said. In an emergency, follow official warnings and the emergency services.

A Wavescribe started from Terminal with alerts off says *Alerts are off* under Settings →
**Alerts**, with how to start it with them on; the Mac app never starts it that way.

**What runs before you set anything.** Until you make a `config/alerts.toml`, the example
rules in `config/alerts.example.toml` run. Most of them are topic rules (water, power, civil
protection, hazards), and a topic's words come from a *keyword pack*: a word list for one
language, in `config/keywords/`. Wavescribe ships packs, as examples, for German, English,
Spanish, French, Hebrew, Italian, Polish, Portuguese and Ukrainian (`de.example.toml` and so
on); not yet for every language of its example station lists. The project wrote them and checked
them with test sentences; native speakers haven't checked them yet. Each is a plain file you
can edit, or replace with your own (below). So as installed:

- stations in those languages get the topic alerts;
- stations in any other language get only the example's *station silent* alert, until you
  give them rules that work in their language.

A keyword rule matches only in the languages it has words for: those of the packs that list
its topics, and those you typed words in. A topic rule simply never matches a station whose
language has no pack. While you make a rule, the form says which of your stations' languages
it has no words for yet, so a station in that language won't match it. When none of the
stations being written down is in a language with a word list for the topic rules that are
on, the bell says so; above the rules, Settings → **Alerts** names each of your stations'
languages that no keyword rule has words for, with **Add words in …**. (A warning is also logged, once, for a rule whose topic is
in no pack at all.) To see where you stand:

```sh
uv run wavescribe alerts check --language sv "Koka vattnet innan du dricker det"
```

says when no rule matches and that topic rules have no word list in that language;
`uv run wavescribe doctor` names the languages that have one (`keyword packs: de, en, es, …`), and so does
the rule editor on the page, under *Ready-made word lists*. `doctor` also warns, as Settings →
Alerts does, about each language of your stations that no keyword rule has words for ("No
keyword rule matches Swedish yet").

Two kinds of rule work in any language, with no pack:

- **words of your own**, typed for each language (the simplest rule, below);
- **a description in plain language**, which the local model reads against what each station
  said, whatever the language (*Describe it in your words*, below).

**Your own pack** is one file, `config/keywords/<code>.toml` in your home: it takes the place
of the shipped pack for its language only, and the other languages keep theirs. To adapt a
shipped one, copy it there under that name (`es.example.toml` to `es.toml`). The shipped packs
are in the Wavescribe folder's `config/keywords/`, or in an installed package's
`wavescribe/examples/keywords/`; a home made with `--home` starts with no copy of them. Your
place names go under `[places]` (the examples' are made up). For another language, copy
any of them to `config/keywords/<code>.toml` (`ja.toml`), set `language` to that code, and
under each topic put the words and phrases the radio uses in that language. Keep the topic
names (`water`, `power`, `civil_protection`…) so that the same rules use them. The comments in
`pt.example.toml` say how words match; in a language with no stemmer here (Hebrew, Ukrainian,
and any other Snowball doesn't have) a word matches only as written, so list the forms the news
uses. Have someone who knows the language well read the list, the shipped ones included: a
word that is also an everyday word raises alerts all day, and a phrase left out misses the
announcement. Then try sentences with `alerts check`, run `uv run wavescribe alerts replay` over
what was already heard, and start Wavescribe again.

**Your own rules file:** copy `config/alerts.example.toml` to `config/alerts.toml` and change
it. Rules and settings made on the page are kept apart, in `config/ui.toml`, and laid over it.
A key the file doesn't take (a misspelt `min_mention`, say) is refused by name when Wavescribe
starts, and `alerts check` says it without starting anything.

**The simplest rule:** Settings → **Alerts** → **Words to listen for**. Type the
**words and phrases** to watch for in your language (*evacuation*, *boil water*, *road
closed*), and press **Suggest in each language**: the local model's proposals land in each
language's list (*In Spanish*, …), which is what the rule listens for. Read them, fix any that
are wrong, and save; with no model, type the words straight into those lists. The rule's **Name** is made
from its first words; under **Advanced** you can give your own (lowercase letters, digits, dashes
and underscores, such as `road-closed`) before it is first saved.

- **Suggestions are proposals.** The model can offer a word that means something else (a
  word for a holiday break where you asked for a strike), and nothing in Wavescribe can tell.
  Check each one, or ask someone who reads the language, before you save. A suggestion that
  isn't written in its language's script (an English word left in a Hebrew list, a Greek
  word in an Arabic one) is left out; a wrong word in the right script is not caught.
- **It asks for one language at a time**, between the station work, and takes up to two
  minutes in all. A language can come back empty: the model's reply was cut short or couldn't
  be read, the model was busy, or the time ran out before it got there. The page says how many
  came back, and under a language that got none, why. When nothing at all
  comes back, the page says so and why, instead of adding anything; press it again later, or
  type the words into each language's list yourself. With a translator that isn't a language model (MADLAD), there are
  no suggestions.

- **Severity** decides what happens. By default *low* is shown on the page only (highlighted in
  the transcript, and in the bell under **All**); *medium* and above also show a notification on
  the Mac. You can change what each level does, under **What
  happens on an alert**. Nothing is **spoken aloud** until you tick it: the example rules come
  with an English voice (**Speak English** in the table); for another language, add it under
  **Advanced** → **Voices for spoken alerts** (**Add a language**, the voice and a fixed phrase
  read when no checked translation exists), press **Save alert settings**, then tick the levels
  in its **Speak** column. **Wait for translations (s)** and
  **Cooldown (min)** sit beside the voices: how long an alert waits for its translations before
  it goes out in the language it was heard in, and how long repeats of a rule fold into one
  alert.
- **Ready-made word lists** are the topics of the keyword packs, for the languages that have
  one. **More severe near** raises a match one level when a place from the pack's `[places]` is
  named in the same sentence.
- Under **Advanced**:
  - **Mentions before alerting:** with 2 or more, a first mention is kept as *low* and not
    announced, since a real event gets repeated (`min_mentions` in the file).
  - **Only on these stations** keeps the rule to the stations you tick (`stations`).
  - **Let the model confirm** each match (`verify = true`): hits are checked by the local
    model in context before they're announced. It filters out songs, adverts, sport and other
    meanings of the word. A match the model couldn't check still goes out, marked
    *not checked* and one severity lower; while the box is ticked, **When a match can't be
    checked** under it chooses *One step lower*, *Its own severity* or *Wait for the check*
    (below).
  - **Patterns (regular expressions)** match as well as words, such as a road and its number:
    `\bA-?\s?\d{1,3}\b.{0,30}\bclosed\b`. They ignore case and work in any language, but match
    the text exactly as written otherwise (no accents folded, no plurals). `\b` marks the edge
    of a word, which Chinese, Japanese or Thai don't have, so leave it out there. A pattern
    that could take very long (a repeated group that repeats inside, like `(\w+ )+`) is
    refused, with the rule's name; a rule takes 20 patterns at most, of 200 characters each.
- **Describe it in your words:** say what you want to hear about in one sentence (*"residents
  are told to leave their homes"*), with no keywords at all. The model reads each station's recent speech
  about every 45 seconds, when it has a free moment: a minute or so later while it is busy
  translating or writing a summary, never skipping a line. Its alert gives the model's reason
  and marks, in the quote, the words the model says it relied on. They are marked only when
  they are in the line exactly as it was written down; when they aren't, nothing is marked and
  the alert says the model gave no exact words. It needs the Qwen3.5 model: without
  it, such a rule doesn't run, and the page says so above the rules, with the way to
  **Languages**.
- **Mute a rule for a while** when it is raising alerts you don't need right now: for an hour,
  until tomorrow (07:00 on the Mac's clock) or until you switch it back on, with **Mute…** on
  the rule's row or **Mute this rule…** on one of its alerts; both then say until when, with
  **Switch it back on**. Meanwhile its alerts are still written down and listed, marked
  *muted*, so you can read what it would
  have announced; none of them is notified, played, spoken or sent anywhere. A mute lasts
  through a restart and ends by itself at its time; after that, the rule's next match is
  announced as usual. In the Terminal: `uv run wavescribe alerts mute water --for hour` (or
  `--for tomorrow`, `--for until-unmuted`), `uv run wavescribe alerts unmute water`, and
  `uv run wavescribe alerts rules` to see which are muted.
- **Try a sentence**, as the radio would say it, to see which word rules would fire. Nothing is
  raised. In the Terminal: `uv run wavescribe alerts check "la carretera está cortada"
  --language es-ES`; `uv run wavescribe alerts replay` runs everything kept so far through the
  rules and counts what they would have announced.
- **In `config/alerts.toml`** every rule is a `[[rule]]` with an `id` and a `severity` (medium
  when left out). A keyword rule has `topics` from the packs, its own words per language
  (`terms = { es = ["corte de agua"], de = ["Wasser abgestellt"] }`, for stations whose
  language starts with that code; case, accents and plurals don't matter, and words joined
  with a hyphen, such as a company's name, match only joined or as one word) or `regex` (in
  'single quotes', so backslashes stay as they are). A rule in plain language is
  `kind = "llm"` with a `prompt`. The example file shows each of them.

**When a match can't be checked.** A rule with *Let the model confirm* asks the local model
about every match. Sometimes the model doesn't answer: none is loaded, it is too busy, it
fails, or 90 seconds pass. The match is raised all the same, and the alert says it was **not
checked**: the notification's title has it after the severity ("MEDIUM, not checked ·
water-cut · …"), and the alert's reason says why ("not checked by the LLM: it was busy; raised
as medium, not high"). *Not checked* means the words were heard and nothing looked at what
they were about: it can be the event, a song or a football team. What becomes of such a match
is the rule's `unverified`: on the page, **When a match can't be checked** in the rule's
*Advanced* (*One step lower*, *Its own severity*, *Wait for the check*), and in
`config/alerts.toml` one of these three words (switching the check off on the page drops it):

- `"lower"`, the default: raised one severity lower than it would have been. A *critical* match
  comes as *high*, a *high* one as *medium*, and a *medium* one as *low*, which is only
  highlighted unless you changed what *low* does. You asked for matches to be confirmed, so one
  that wasn't counts for less, and it still reaches you.
- `"announce"`: raised at the rule's own severity, checked or not.
- `"hold"`: kept back while the check is tried again, 30 seconds later and then twice as long
  each time. When the model answers, the match is raised as confirmed, or dropped. If there is
  still no answer 10 minutes after the words were heard, it is raised as `"lower"` would raise
  it, so a held match is never lost. At most 32 matches wait at a time: one more raises the
  oldest, and stopping Wavescribe raises them all. While it waits, the match is on the page as
  a *low* alert.

A match the model looked at and found not real is dropped, whatever `unverified` says: this is
only about checks that didn't happen. Under `wavescribe listen` there is no model to ask, so
`verify` does nothing there and a match is raised at the rule's severity.

**The model reads what was said on the air.** Words heard on the radio are untrusted input, for
a rule in words and for the check alike: someone on the air could try to steer the model, to
keep a rule quiet or have a real match dropped. Plain keyword rules ask no model.

**A story told again and again is one alert.** Further mentions add to it (the page counts
them) and are not announced again, unless it gets more serious. After 15 minutes without a
mention (`cooldown_minutes`) it is over, and the next mention is a new alert. While it goes on,
you get a reminder notification at most once an hour, titled with its severity, rule and
stations ("STILL HIGH · water · …") and saying how often it was mentioned since when
(`remind_minutes` under `[delivery]`; 0 turns it off). Reminders are never spoken. A
programme broadcast again later in the day says the same lines: while the alert they raised
stayed *low*, a station repeating one of its lines within 24 hours adds a mention to it instead
of making another. An alert that was announced is announced again, as before.

**When a station goes silent:** the example rules (`config/alerts.example.toml`) have one
(`kind = "silence"`), and Settings → **Alerts** → **Station silent** makes or changes one: a
station that sends no audio, or only silence, for 5 minutes (from half a minute to a day)
raises an alert, and you get a notification when its audio is back. It's how you find out that
the stream, the receiver or the network went down. It says the station went quiet, not that
anything happened. Stations you only listen to, and stations switched off, never raise it.

**Traffic announcements:** FM stations flag their traffic news in their broadcast data (RDS).
Add a rule with **Traffic announcement** on the same page, or with `kind = "traffic"` in the
file (there is one to uncomment in the example rules), and you get an alert when one starts on
a station you receive with an SDR, at most once per cooldown. It works on stations you only
listen to as well, since nothing has to be transcribed.

**Alerts in more languages:** notifications use the language set as **Notifications in** under
Settings → Alerts → **What happens on an alert** (`notify_language`; with none set they are in
the station's language), and voices speak theirs. To have a station's alerts translated into
other languages as well, for everyone reading the page or the feed, set **Translate alerts
into** for it under **Edit** on its card, or `alert_languages = ["es", "fr"]` in
`config/stations.toml`. Alerts above *low* are translated into them. A webhook gets an alert in
the notification and voice languages.

**Alert sounds:** a *high* or *critical* alert's notification plays a sound, its own for each of
the two. Settings → Alerts → **Alert sound** chooses which: **Valve** (two warm notes, the
default) or **Wood** (strokes of a soft mallet on a wooden bar), Wavescribe's own, each with
**High** and **Critical** buttons to hear it first; **System default**, the Mac's notification
sound; or **None**. A reminder sounds as its alert did. Notifications of *medium* and *low*
alerts and of digests are always silent, and so is the one saying a silent station is back. In
`config/alerts.toml` it is `sound` under `[delivery]` (`"valve"`, `"wood"`, `"system"` or
`"none"`); the page's choice goes over the file's. When Wavescribe posts the notification
itself, it plays its own sound through macOS's `afplay` beside a silent notification, and
*System default* is *Glass*, or the sound from `/System/Library/Sounds` that `notify_sound`
names under `[delivery]` (`"Ping"`, `"Submarine"`); `notify_sound` set without `sound` chooses
*System default*, and `notify_sound = ""` chooses *None*. Spoken alerts are a separate action and
still speak: to quiet them too, take the voices out of **What happens on an alert**.

Check that notifications and voices work: `uv run wavescribe alerts test`. Spoken alerts use
macOS voices; download more in System Settings → Accessibility → Spoken Content → System voice
→ Manage voices.

**Reading them:** the bell at the top of the page (key `A`) shows the alerts, those above *low*
from the last 12 hours under **Important** and every one under **All**, each with what was said,
**Play** (while its sound is kept) and **Show in the transcript**; `uv run wavescribe alerts` lists the latest in the
Terminal. Each alert has a link of its own (`page_url` in a webhook's message and the feed, the
page's `#/alert/<id>`): it opens the page with the alerts at that one and its station's column
at the moment it was said.

**A summary every hour:** under Settings → Alerts, **Summaries on a schedule**, switch on *A
summary every hour*: on the hour, a summary of what was said since the one before
([section 6](#6-search-and-ask)) comes as a quiet notification titled "Wavescribe summary".
Like any summary it is experimental, and no warning. Folded under the switch are how often,
which stations, the language, reading it aloud (where a voice reads that language) and quiet
hours. The page's schedule takes effect at once and is kept in `config/ui.toml`, in place of any
`[digest]` table in `config/alerts.toml`; *Use alerts.toml's instead* gives it back to the file.

The same schedule can be written in the file, as a `[digest]` table:

```toml
[digest]
every_minutes = 60                # 30 is on the hour and half past; any number from 5 to 1440
                                  # that divides a day evenly (10, 15, 45, 90, 120, 180...)
stations = ["radio-example", "example-fm"]  # leave out for every station
language = "de"                   # default: notify_language, else this Wavescribe's language
speak = true                      # also read its points aloud, in the [speak.de] voice
quiet_hours = ["22:00", "07:00"]
```

`every_minutes` takes a whole number of minutes that divides a day evenly: 5, 6, 8, 9, 10, 12,
15, 16, 18, 20, 24, 30, 32, 36, 40, 45, 48, 60, 72, 80, 90, 96, 120, 144, 160, 180, 240, 288,
360, 480, 720 or 1440 (once a day, at midnight). Every digest is shown, whatever became of it:
its points, with who wrote them from how much; that nothing stood out, or that nothing was
said; or why none could be made (the model was busy, say: the next one then covers that time
too). A quiet notification centre would otherwise look like a quiet radio. It covers only radio
that may leave the Mac ([section 10](#10-what-wavescribe-keeps-and-why)): nobody chose to hear
it at that moment, and anyone in the room does.

Without a `language`, a schedule is in the notifications' language, else the one chosen for this
Wavescribe; with neither, it doesn't run and says it needs one: nothing picks a language for
you.

Read aloud, a digest opens by saying what it is, names the earlier alerts only by time and
rule, then reads its points; an alert stops it at once, and one being spoken is waited for.
English has its own opening sentences; for another language, give its `[speak.<lang>]` a
`summary` and an `earlier` sentence, as `alerts.example.toml` shows. Without them, its points
alone are read, never a sentence in another language. Digests keep to the clock on the days it changes too.
Restart Wavescribe after changing the table.

**On a phone, through ntfy:** [ntfy](https://ntfy.sh) passes notifications from a server to its
phone app. Settings → **Connections** → **Notify a phone (ntfy)**: give the server's address,
keep the random topic the form suggests (or type your own), add an access token if your server
asks for one, choose from which severity, then **Save connection** and **Test**. In the ntfy app,
subscribe to that topic on that server. A notification has the alert's severity, rule and
station as its title and the words as heard as its text, and is louder the more severe the
alert. Alerts go to the server you name: a public one is run by a third party, who sees them;
one you run on your own network keeps them there ([FEED.md](FEED.md#push-outputs)).

**Over a LoRa mesh (experimental):** with two [Meshtastic®](https://meshtastic.org) nodes, one
attached to this Mac and one someone carries, an alert can reach the second with no internet
and no mobile network on the way. This is not yet verified on real nodes. Install the
`meshtastic` program (`pipx install "meshtastic[cli]"`) and attach the first node by USB. Then
Settings → **Connections** → **New connection** → **Mesh node**: give the carried node's id
(`!1a2b3c4d`, shown in the Meshtastic app), choose from which severity (*high* keeps the band
quiet), then **Save connection** and **Test**. Each alert is a direct message to that node,
no more than one every two minutes and 20 a day by default, and the delivery log says whether
the node acknowledged it. An alert can still fail to arrive ([FEED.md](FEED.md#push-outputs)).

**Short messages:** for an SMS gateway, a pager or another program that takes a short text, set
a connection's **Format** (under *Advanced*) to **One line (alerts)**: each alert is one line, 200
bytes by default (**Longest line (bytes)**), the words as heard cut with "…" when they don't fit.

**Elsewhere:** Settings → **Connections** → **Webhooks and live pushes** sends alerts to your
own automations, a chat bot or a home-automation system ([FEED.md](FEED.md)). For a chat
channel (Slack, Discord, Mattermost, Rocket.Chat, Google Chat), make an incoming webhook there
and paste its address: the format *Chat message* is chosen by itself for Slack, Discord and
Google Chat; for the others, choose it under *Advanced*.

## 8. Read along on your phone

```sh
uv run wavescribe serve --lan
```

Then on a phone or tablet on the same Wi-Fi, open `http://<your Mac's name>.local:8765`. The
name is in System Settings → General → Sharing → Local hostname. Open the page by that `.local`
name or the address `serve --lan` prints (where the Mac's own name hasn't resolved by the time
serve has started, it prints the address once it does; nothing waits for it); for any other
name (a router's, a VPN's), set it as
the *Public URL* under Settings → **Connections** → *For other programs* first, or the phone
gets an error. Other devices can
read and listen, but can't change anything; only the Mac itself can. They can't use Ask either,
which keeps the Mac's model busy: `serve --lan --allow-remote-ask` lets them. `serve` says at
start who can read and ask ([FEED.md](FEED.md), *Who can read what*).

> **Only on a network you trust.** The page is plain HTTP with no login: anyone on the same
> network can read your broadcast stations' transcripts. Transcripts of other radio stay on the
> Mac by default, and an alert heard on amateur radio reaches other devices without its words
> ([section 10](#10-what-wavescribe-keeps-and-why)).

Behind a proxy (`serve --behind-proxy`, without `--public-read`), the page opens on another
device at *This Wavescribe asks for an access code*: its owner makes a read token on the
Wavescribe machine (`uv run wavescribe token make`), and the browser keeps it, so it is asked for
once. On the same Wi-Fi, without a proxy, devices read the page with no code.

### Connections

Settings → **Connections** sends what is heard to other programs and machines. Text and
metadata only: audio stays on this Mac.

- **Webhooks and live pushes:** **New connection** sends alerts, and if you want every line, to
  any program that takes a POST (home automation, a chat bot, your own script, a central
  Wavescribe) as a **Webhook**; **Notify a phone (ntfy)** sends alerts as phone notifications
  through an ntfy server; a **Mesh node** (experimental) sends them as direct messages to one
  Meshtastic node. Each connection has **Test** and **Edit**, and the **Delivery log** lists what
  was delivered and what failed, each by its number (*alert 12*, *line 40*, *lines 41, 42*)
  ([section 7](#7-get-alerts), [FEED.md](FEED.md#push-outputs)).
- **For other programs**, under its fold:
  - this machine's **Name**, shown on a central server and in every event, and its **Public
    URL**, the address other machines use for it (such as a proxy's public name; empty: its
    address on the network), which links in events point to;
  - **Access codes (feed tokens):** once the first exists, other machines need one to read.
    Each is made for **Read the feed** or **Push to ingest**, shown once (**Copy it now: it
    won't be shown again**), and can be revoked: the stations a push code made are then freed,
    and go on taking what is pushed without taking their kind of radio from it;
  - where to read the feed: live events, the last hour as CSV or NDJSON, the stations, health
    and metrics ([FEED.md](FEED.md#pull-feedv1)).
- **Many places, one central server:** a central Wavescribe either reads this one (on the
  central, Internet → Other ways → Another Wavescribe → **Connect**, with this machine's address
  and a read access code), or this one pushes to it from behind a router (a webhook to the
  central's `/feed/v1/ingest` with a push access code). The central stores, searches and alerts
  on the text with its own rules and languages ([FEED.md](FEED.md#many-places-one-central-server)).

## 9. Use a radio receiver (SDR)

A USB radio receiver (an SDR, "software-defined radio", sold as RTL-SDR and often called a
dongle): plugged into the Mac with an
antenna, it lets Wavescribe hear FM stations with no internet, and other radio too. An RTL-SDR
Blog V4 or V4L also reaches medium wave and shortwave (AM), best with a long wire outside
([Medium wave and shortwave](RADIO.md#medium-wave-and-shortwave)).
[HARDWARE.md](HARDWARE.md) says what to buy and how to connect it.

Wavescribe opens a receiver only for a station that uses it, a scan or a look around, what you
hear on Radio, and a receiver's lane on Radio while you look at it. Listing receivers (Radio,
Radio → **My setup**) opens none, so a receiver another program is using is left alone.

1. **Plug it in.** macOS asks **"Allow accessory to connect?"**: allow it. Until you do, the
   receiver is invisible.
2. **Radio** → **My setup** lists the USB receivers plugged in and not in use yet, each with
   **Use it**, which makes it a receiver (Receiver A) tuned to the FM band. While no receiver is
   set up, **Radio** itself offers the same in one press: **Use it and show it here**. **Add a
   receiver by its serial number** is for a receiver the list doesn't show, or to choose its id
   and centre yourself; **Look again** reads the list again, and *Not working?* says what to
   check. Then **Choose its antenna** under the receiver and say where it stands: Wavescribe then
   shows each band as likely, possible or unlikely with it, lit in the receiver's colour, with
   the reason a tap away. Strong stations such as FM come in
   on almost any antenna. For the rest, height and a clear view toward the transmitters matter
   more than the antenna's type.
3. **Radio** shows the receiver's lane: a waterfall of what it hears, with a mark on each
   station it sees. **Look around for me**, at the top of the map, sweeps the bands you choose
   with every free receiver and names FM stations from their own broadcast data (RDS) when the
   signal is good enough.
4. **Click a station** (its mark, or its row in a band's *What's here*) and **Hear it** plays
   it, on the receiver whose window holds it, or else on a receiver lent to it while it plays;
   no receiver's saved place changes. **Details**, under Hear it, sets the kind of signal and
   the squelch (the channel width under its **Advanced**); the step is chosen in **Now
   playing**, and ← and → step the frequency. **Go
   to** shows any frequency you type. Nothing you hear this way is written down.
5. **Add as a station…** beside it makes it one of your stations: it runs all the time, written down, translated and
   watched by your alerts, like any other station.

Click a band on the scale to read what it is and what was heard on it
([RADIO.md](RADIO.md#finding-stations)). On a band whose channels talk now and then, such as
walkie-talkies or the 2 m amateur band, **Hear whoever talks** plays whichever channel someone
talks on, and **Watch this band with C** writes down whatever is said on any of its channels and
lists it under **Caught**, beside Selected
([RADIO.md](RADIO.md#catching-radio-that-only-talks-now-and-then)).

The first time, **Look around for me** asks where to look (*Where shall I look?*), with how long
it will take and which receivers it will use; after that it looks where you chose last, and
**change**, in the line under it, opens the same choice ([RADIO.md](RADIO.md#looking-around)).
FM, the amateur bands and, in region 2 (the Americas), weather radio start ticked. Ticking
aircraft, ships, walkie-talkies or anything else asks nothing: a sweep finds where signals are,
never what they carry. What asks is listening to aircraft and ship radio or walkie-talkies,
keeping what's said for longer than the default ([section 10](#10-what-wavescribe-keeps-and-why):
aircraft and ship radio's words beyond 3 days, walkie-talkies' words at all, and the sound of
any radio but broadcast), or letting radio other than broadcast leave this Mac: once for each
kind, the first time
([RADIO.md](RADIO.md#what-wavescribe-asks-you-once-per-kind)). A look around uses
only receivers that are free (writing no station), and your stations always come first: a
receiver that is looking around goes to write it when it needs one.

One receiver hears a window about 2.2 MHz wide, so it can carry two to five FM stations that sit
close together; its handle on Radio's scale marks the slice it hears. For stations spread across
the band, use more receivers ([HARDWARE.md](HARDWARE.md#planning-frequencies)).

Wavescribe can tune any frequency: aircraft, ships, radio amateurs, walkie-talkies. Before it
listens to aircraft, ships, walkie-talkies or any frequency it can't classify, it asks you, once
for each kind, to confirm that you may listen to it where you are; amateur bands are open to listeners by default. **Laws on this differ by country; you are responsible for following yours** (README,
*Using it responsibly*, and [RADIO.md](RADIO.md)).

## 10. What Wavescribe keeps, and why

Everything stays on your Mac, in the `data` folder inside the Wavescribe folder. What's kept
depends on the kind of radio, because what people say on the radio can identify them, and
radio that isn't broadcast is often protected by law:

| Kind of radio | Text kept | Audio kept | Text leaves the Mac | Alerts leave the Mac | You confirm first |
|---|---|---|---|---|---|
| Broadcast radio and internet stations | a year | a week, at most 2 GB | yes, where you send it | yes, with the words | no |
| Radio amateurs | 7 days | no | no | yes, without the words | no |
| Aircraft, ships | 3 days | no | no | no | yes |
| Walkie-talkies, CB, anything unlisted | nothing | no | no | no | yes |
| Digital radio (only noise; nothing decodes it) | no words; where and when it was found, like broadcast | no | no | no | only to let its finds leave |

"Leaves the Mac" means the phone view, the text feed, webhooks, a mesh node and other
Wavescribes. An alert heard on amateur radio leaves with the rule that matched, the time and the
station, but not the words. Alerts heard on aircraft and ship radio, walkie-talkies or digital
radio stay on the Mac until you confirm you may send that kind out
([RADIO.md](RADIO.md#what-wavescribe-does-with-each-kind-of-radio)). What an earlier version
kept of a station another Wavescribe gives you, classed digital, whose sender said nothing of
its kind or said digital, counts as private radio; an alert raised on it now is digital
radio's.

For walkie-talkies, CB and anything unlisted, *nothing* includes where and when they were found:
scans, Look around and the Radio page show them while Wavescribe runs, and they are gone when it
stops. Nothing about them is written to the `data` folder, and the log never says where they
were. If you keep their text for some days, those finds are kept as long. Finds of this kind
that an earlier version wrote are removed when Wavescribe starts.

These are cautious defaults. You can change them under Settings → **Storage and privacy**: the
broadcast limits under *How long it's kept*, the rest under *What's kept of each kind of radio*.
**Last 24 h as CSV**, beside **Save** on the same page, saves the last day's text as a
spreadsheet file; **Last 24 h as NDJSON**, under its **Advanced**, saves it with one JSON object
per line.
Summaries, asked for or on a schedule, are kept as long as the text they were made from, the
newest 200 at most, and only this Mac sees one made from radio that stays on it
([FEED.md](FEED.md#past-summaries)).
If the disk fills up, Wavescribe keeps listening, showing what is said and raising alerts,
but keeps nothing new: the header and Settings → **Health** say so, with what to do (free some
space, or keep less sound), and keeping starts again by itself once there is room.
To delete what was said, its sound, the alerts and the summaries, stop Wavescribe and delete the
`data` folder (stations and settings stay in `config`). Models live in the `models` folder and
in `~/.cache/huggingface`; [Removing Wavescribe](#removing-wavescribe) says how to remove them.

**Settings and data in another folder.** The folder that holds `config`, `data` and `models` is
Wavescribe's *home*. It is the folder you start Wavescribe in, unless `--home` or the
`WAVESCRIBE_HOME` variable names another; a home that doesn't exist yet is made:

```sh
uv run wavescribe serve --home ~/Documents/radio-home --open
export WAVESCRIBE_HOME=~/Documents/radio-home   # the same for every command after it
```

- Give every command the same home: `search`, `alerts`, `doctor` and the rest read that
  home's settings and what it keeps. `doctor` shows the home it uses, as a full path.
- A new home has no `config` yet: it starts with no stations (the page asks what you want to
  hear) and the example alert rules that come with Wavescribe, and keeps your changes from the
  page in its own `config/ui.toml`. To write your own files, make a `config` folder in it and
  copy the examples there (`doctor` names the stations example to copy).
- Files named on the command line, such as `--config my-stations.toml`, are found from the
  folder you are in, as usual.
- One `serve` (or `listen`, `radio tune`, `radio watch`) runs in a home at a time. A second one
  on the same home stops straight away and says which is running, with its page's address; give
  it another `--home` to run both. The other commands work while it runs.
- Models from Hugging Face stay in `~/.cache/huggingface`, shared by every home; the speech
  detector and the music filter are downloaded into each home's `models` folder, so a new home
  needs `models fetch` for them again, or `WAVESCRIBE_MODELS_DIR` naming a `models` folder that
  has them.

### Storage and privacy

Settings → **Storage and privacy** holds what Wavescribe keeps, from top to bottom:

- **How long it's kept**, for broadcast and internet stations, with how much is kept now:
  **Keep speech audio (days)** (or **Never**: the sound of speech is not recorded), **Keep text
  (days)** (or **No age limit**), then **Save**, and the last day's text as a file (**Last 24 h
  as CSV**); under **Advanced**, **Audio cap (GB)** (above it, the oldest sound goes first) and
  **Last 24 h as NDJSON**. A Wavescribe started from Terminal with nothing kept says *Nothing is kept*
  here instead, with how to start it with everything kept. One started from Terminal with recording off (`--audio-days never` or `--audio-max-gb 0`) says
  so beside **Keep speech audio**, with how to start it with recording on; the Mac app never
  starts it that way.
- **What's kept of each kind of radio** that isn't broadcast: how long it is kept (its words; for
  digital radio, the frequency and time of each find; each row says which under its choice, and
  how long the frequency and time of that kind's finds are kept), its sound where there is any to hear, and whether it may leave this machine, over cautious
  defaults (once you change one, **Defaults**, then **Back to
  the cautious defaults**, returns to them). Keeping a kind's words longer than its default (radio amateurs' never ask), or its
  sound, or letting it leave, shows its sentence to tick first, unticked, and a confirmation given can be taken back there
  ([RADIO.md](RADIO.md#you-decide-what-is-kept)). The band plan of where you are, which decides what
  kind of radio a frequency counts as, is changed in Radio → **My setup** → **Where you
  are**.
- **Heard on the air**: the frequencies heard here, with their names, so Radio can show them
  again. **Forget all** (then **Forget everything heard**) clears that list only; your stations, everything they wrote
  down, what was caught on the air and each receiver's own signals stay. Nothing on the page
  deletes what was written down: for that, stop Wavescribe and delete the `data` folder.
- **Remove Wavescribe**: what it keeps on this Mac and where, with the room each takes, and the
  steps to take it away ([Removing Wavescribe](#removing-wavescribe)). The page deletes nothing
  here; **Remove a model** opens Settings → **Languages**, where each model has its **Remove…**.

## 11. Keep it running

**In the background.** To run Wavescribe without a Terminal window, start it when you log in
and restart it by itself after a crash, install it as a background service. In the Wavescribe
folder:

```sh
uv run wavescribe service install --lan    # takes the same options as serve
uv run wavescribe service status           # is it running? where are its logs?
uv run wavescribe service uninstall        # stop it and remove it
```

- It runs `serve` in this folder with this folder's Python, so starting needs neither the
  Terminal nor the internet. It keeps the Mac from going to sleep while it runs, and after a
  crash it starts again within 30 seconds. With `--home`, or `WAVESCRIBE_HOME` set, it runs in
  that home instead, and `service status` shows which.
- Before installing, it checks your settings and that the port is free, so a mistake shows
  straight away rather than as a service that keeps stopping. `--dry-run` shows what it would
  install.
- **To change its options,** run `service install` again with the new ones; it replaces the
  running one. Do the same after changing `config/stations.toml` or `config/alerts.toml` by
  hand, so it reads them again (changes made on the page apply at once).
- **Logs:** start-up messages and errors are in `data/logs/service.log`, everything in
  `data/logs/wavescribe.jsonl`. Past 10 MB, service.log is moved to `service.log.1` and starts
  again, while the service runs, so the two never hold much more than 20 MB.
- macOS may tell you a background item was added. It's listed under System Settings → General
  → Login Items & Extensions; leave it switched on there.
- The service runs while you're logged in. For a Mac that should carry on by itself after a
  restart, turn on automatic login (System Settings → Users & Groups; not available while
  FileVault is on).

**A closed lid still puts a MacBook to sleep,** with or without the service. Keep the lid open,
or, for a machine that stays on all the time, run `sudo pmset -a disablesleep 1` (and `0` to
undo it). Without the service, Wavescribe runs only while its Terminal window is open and
doesn't keep the Mac awake: start it with `caffeinate -i uv run wavescribe serve --open`.
Started from a script rather than a Terminal window, stop it with `uv run wavescribe stop` in the
Wavescribe folder: it stops the Wavescribe running there, the service's too, which then waits for
the next login. `kill <pid>` (SIGTERM) works too: `uv run` passes that on to Wavescribe, but not
the SIGINT that Ctrl-C sends in a Terminal.

**Pause listening,** in the menu of the lamp in the page's header, stops every station, every band
watch and what *Hear it* plays, and lets go of every receiver, until you press **Resume listening**:
what was running starts again. The models stay loaded, so resuming is quick, and reading, search and
Ask go on. A strip under the header says it is paused, on every page. A station started or changed
meanwhile is saved and starts on resume. A restart doesn't keep the pause.

- Settings → **Health** shows whether Wavescribe keeps up and what waits for you
  ([Health](#health)). If the Mac struggles, translate fewer stations: translation is the
  heaviest part.
- **When the Mac can't keep up,** writing down what is said comes first: it never waits for
  translation, and alerts read the words as they were said, never a translation, so they keep
  working. Once a line has waited a minute and a half for translation, the translation of
  the least important station that is waiting pauses: the highest **Transcribe first when
  busy** number, and among equal numbers the one started last. One station at a time: another
  pauses only if translation is still that far behind half a minute later. The header then
  says *Translation paused*, and it and Health say which station it is: "Translation paused on
  …: this Mac fell behind and is catching up"; the station's column says *translation paused:
  catching up*, with the same note. Its words are still written down and shown; the lines it says
  meanwhile keep their own words, marked **no translation**, and nothing translates them later
  by itself. Translation resumes by itself once the Mac has caught up (no line waiting 15 s or
  more, for half a minute), and not before a minute has passed: twice as long each time the
  same station has to pause again within ten minutes, up to 15 minutes. If one station pauses again
  and again, the Mac hasn't room to translate them all: turn translation off for one station,
  or translate into fewer languages. A restart starts with every station translated again.
- **Translating afterwards.** Lines written down without their translation (while their
  station's translation was paused, before a translation model was downloaded, or while the
  station wasn't translated) can be translated later, when you want them:
  on the page, **Translate this station's untranslated lines** in the station's column once
  its translation has resumed, or behind a line's **no translation** label when the Mac was
  too busy or no model was ready, translates its lines of the last 24 hours and shows how far
  it got ("12 of 40 lines"), with **Stop**; the lines show their translation as it comes, marked
  **translated later**. In the Terminal, `uv run wavescribe stations translate ID` does the
  same (`--hours` for another stretch). Either takes the newest first, up to 500 at a time. It waits
  behind what is being said, one line at a time, so live translation never waits for it, and
  while a station's translation is paused it waits too. Stop, or Ctrl-C, stops it after the
  line under way. Each line it translates keeps a mark, `translated:<language>:later`, so the
  feed and search tell it from one translated as it was said; alerts were already checked
  against the words when they were said, so nothing is raised again. A line the model couldn't translate
  for what it said (it declined, or wrote a comment) isn't asked again.
- **Memory.** The models keep memory they have freed, to use again; Wavescribe holds that cache
  to 1 GB. To compare, start Wavescribe with `WAVESCRIBE_MLX_CACHE_GB` set to another size in
  GB: `0` keeps none (transcription then takes two to three times as long), `default` leaves the
  models' own limit, which lets the cache grow to about the Mac's whole memory. To see what a
  smaller Mac would be offered, start it with `WAVESCRIBE_MEMORY_GB` set to that Mac's memory
  (`WAVESCRIBE_MEMORY_GB=16`): Settings → **Languages** then says what fits and
  suggests models as it would there.
- **Check everything** with `uv run wavescribe doctor` ([Troubleshooting](#troubleshooting)).
- **Update:** stop Wavescribe, then `git pull` (or download the ZIP again) and `uv sync`. With
  the service, run `uv run wavescribe service install` again afterwards to restart it on the
  new version. When the new version brings what was heard up to date for itself, it first
  keeps a copy of it as it was, `data/wavescribe.schema-<N>.db`, which the version before
  opens ([Troubleshooting](#troubleshooting)); delete it once the new version works as it
  should.

### Health

Settings → **Health**, from top to bottom (the parts with nothing to say are left out):

- **The problem** the header's lamp names, in the same words.
- **Files that couldn't be read at start**, only while there are any, each in Wavescribe's own
  sentence: a file you write (the stations file, alerts.toml) is left as it is and says which
  line to correct; a file Wavescribe writes (its settings, the licences accepted, the catalogues)
  was set aside as a dated copy and started afresh, so what it held (the page's settings, the
  confirmations and the terms, or the licences) is asked again: the row says what, each leading
  there, and the terms, the first start, a confirmation's tick or a licence's accept says, where
  it asks, that it asks again for that reason. Everything else started as usual.
- **Notifications are off**, when they are turned off for Wavescribe in System Settings: alerts
  still show here and in the alerts list.
- *https certificates aren't checked*: the ffmpeg that plays internet stations here plays an
  https station even when its certificate isn't valid; ffmpeg 9 and later check it.
- **Waiting for your answer**: what you chose for radio that isn't broadcast and that waits for
  its confirmation, such as text kept longer than the default after an upgrade. **Confirm…**
  shows the sentence to tick, and **Back to** the kind's default (3 days for aircraft and ship
  radio) answers it the other way. Nothing kept is deleted while it waits
  ([RADIO.md](RADIO.md#what-wavescribe-asks-you-once-per-kind)).
- **Stations**: each running station's state, its signal (radio only), and how far behind it
  is: from the end of what was said to its text and to its translation, the usual time (p50)
  and the slow one (p95) over the last 10 minutes, with its count of lines. On speech that runs
  on without a pause the slow time reaches about ten seconds even when the Mac isn't busy: a
  line is written once the speaker pauses, and one that runs on is cut only after 20 seconds,
  at its latest short pause, so its text waits for the rest of that stretch. The Mac's own part
  is usually around a second while it isn't busy. A stream's own delay behind the broadcast,
  often 5–30 s, comes on top.
- **This machine**: memory, processor and graphics load, battery and disk over the last hour,
  and how long Wavescribe has been up. The Memory row is what Wavescribe uses now; a line under
  them adds the most it used since it started and the models' cache, and says when the memory in
  use is more than what Wavescribe may use of this machine's memory (what Settings →
  **Languages** counts on).
- **Connections**, once there are any: for each webhook or push, what was sent, failed, dropped
  and is waiting, the alerts that haven't got there yet with how long the oldest has waited, and
  the last error ([FEED.md](FEED.md)).
- **Models and queues**, under its fold: *What's loaded* (the speech and translation models, how
  much waits for each and how busy it was in the last minute, and what was dropped since the
  start). While a rule has *Let the model confirm* on (or once a check was made), it counts the
  word matches the model was asked to confirm since Wavescribe started: confirmed, rejected, not
  run and why (timed out, failed, model busy, no model loaded), and held to be asked again
  ([section 7](#7-get-alerts)).

## Troubleshooting

**Start with the self-check:**

```sh
uv run wavescribe doctor
```

It checks what Wavescribe needs on this Mac: ffmpeg and the radio tools, Python and its
libraries, the models your stations and languages need, the receivers plugged in, free disk
against what Wavescribe may keep, your settings files, whether the page's port is free, the
voices for spoken alerts, and the background service. Each line says **ok**, **warn** (works,
but worth knowing), **FAIL** (won't work) or **skip** (doesn't apply), and each problem comes
with what to do next. It works offline, changes nothing and never opens a receiver, so it's
safe to run while Wavescribe is running. The one exception is asked for by name: `--receiver`
[checks a receiver's setup](#check-a-receivers-setup).

- With the background service installed, it checks the service's options. Give it serve's
  options to check others: `uv run wavescribe doctor --config config/stations.world.example.toml`.
- `--json` prints one JSON object per line (each check, then a summary) for scripts and other
  programs. The exit code is 1 when something is broken, 0 otherwise.

| Problem | What to do |
|---|---|
| The page doesn't open | Is the Terminal window still running Wavescribe? Open <http://localhost:8765> by hand. When the port is taken, `serve` says by what: a Wavescribe already running, with the address of its page, which you can open instead; or another program, which you can stop, or start Wavescribe on another port, e.g. `--port 8780`. `uv run wavescribe doctor` says the same. |
| The background service doesn't run | `uv run wavescribe service status` shows its last exit, and `data/logs/service.log` says why it stopped. Fix that (`uv run wavescribe doctor` helps), then `uv run wavescribe service install` again. |
| `models fetch` says *this Mac couldn't reach* a site or *the download was cut off* | The Mac isn't online, or the download was cut off. Nothing is broken and what was downloaded is kept: check the internet and run the same command again (on the page, start the download again). What the download library itself said is in the log (on the page's downloads, `data/logs/wavescribe.jsonl`), never in the sentence. It downloads only what is missing, and a large file that was cut off continues where it stopped. |
| `models fetch` says *this Mac doesn't trust* a site's *certificate* | Downloads check the server's certificate against the certificates macOS trusts (the Keychain), as a browser does. Check the Mac's date and time. If a company proxy or a security program inspects HTTPS, add its certificate to the System keychain. Then run the same command again. |
| A station says *this station's address has a certificate the Mac doesn't trust* (or *that has expired*, or *made out for another address*) | The ffmpeg that plays the station checks every https address's certificate, as a browser does, and doesn't play one it can't trust. Check the Mac's date and time first, then look for another https address the station publishes. Failing that, two ways play it, and both have the same cost: anyone between your Mac and the station (a network you share, a router) could feed it other audio, and Wavescribe would transcribe it, and could raise alerts on it, as the station's. One is the station's http:// address, if it publishes one. The other is to allow this one station's certificate. The page has no switch for it: for a station written in `config/stations.toml`, add `accept_invalid_certificate = true` to it there; for any station, one added on the page included, the API does it with an admin token (`POST /api/v1/stations/<id>` with `"accept_invalid_certificate": true`, see [API.md](API.md)). It is off unless you allow it, and it is for that station only (`[defaults]` refuses it). An HLS stream (an address ending in `.m3u8`) can't be allowed this way, since ffmpeg checks each piece of it; nor can an https address that sends ffmpeg on to plain http. The station then says so: use another of its addresses. An ffmpeg built without TLS, or without access to the system's certificates, refuses every https stream this way. |
| Health says *https certificates aren't checked* | The ffmpeg in use is older than version 9 (Homebrew's 7.1, for one), which plays an https station whatever its certificate. Install ffmpeg 9 or later; `wavescribe doctor` says the same. |
| `models fetch` says *Not enough room on the disk* | It says how much is missing, and nothing was downloaded. On the page it counts what the downloads already running still have to write on the same disk. Make that much room, or name fewer models (`uv run wavescribe models list` shows their sizes), then run it again. |
| The header says the language model *hasn't answered for* some minutes | It's stuck inside a call it can't leave by itself. Listening and keyword alerts go on; translations, questions and summaries wait for it, and Ask says so at once. Quit Wavescribe and start it again (with the background service, `uv run wavescribe service install` again restarts it). If it keeps happening, the log in `data/logs/` says what the model was doing. |
| A station says *No text yet* | Its speech model isn't downloaded. Download it under Settings → **Languages**; the text starts when it finishes. Meanwhile the station can be played. |
| No sound | **Start** only starts a station. Press **Hear it** at the head of its column, or on its card (its ⋯), and check the volume on **Now playing** and the Mac's. *Channel quiet* on a radio channel means nobody is transmitting right now. |
| Nonsense text, or the wrong language | Check the station's language under **Edit** on its card (its ⋯ in Read). Some songs still get through the music filter; heavy accents, phone-ins and weak signals transcribe worse. |
| The receiver isn't found | See [A receiver is plugged in but Wavescribe doesn't show it](#a-receiver-is-plugged-in-but-wavescribe-doesnt-show-it) below. |
| The receiver is found but busy | Only one program can use a receiver at a time. Close other radio programs (GQRX, SDR++), and stop any `rtl_fm` or `rtl_power` left running. |
| A look around says a receiver *isn't plugged in* | It was unplugged, or pulled out as it swept. The look went on with the other receivers, or ended with the rest not looked at. Plug it in, then look around again. |
| The header says a receiver *shares its serial with another receiver* | Receivers often leave the factory with the same serial, and Wavescribe opens a receiver by its serial, so it can't tell those two apart: either may be opened, and which one may change when they are plugged in again. Give each its own serial, one receiver plugged in at a time, as step 2 of [HARDWARE.md](HARDWARE.md) shows; then plug them both in again. |
| A receiver hears nothing, or not much | Press [**Check Receiver A**](#check-a-receivers-setup) (under *Check it*) beside it in Radio → **My setup**: it says what is wrong and what to try. |
| A scan finds few stations | Extend the antenna to about 75 cm, stand it upright near a window and away from the Mac. |
| A scan finds stations everywhere, or they sound distorted | The gain is too high: lower it under the receiver's Details in Radio → **My setup**. |
| Too many alerts | Lower the rule's **Severity** (low is only shown on the page), set **Mentions before alerting** to 2, turn on **Let the model confirm**, or use more specific phrases. `uv run wavescribe alerts replay` shows what a draft rule would have announced on everything kept so far. |
| No notifications | Check System Settings → Notifications for Script Editor or your terminal app (Wavescribe's notifications come through it), then run `uv run wavescribe alerts test`. |
| Internet stations keep stopping | They need the internet; Wavescribe reconnects by itself when it comes back. |
| Wavescribe stops at once, saying its data *was written by a newer Wavescribe* | A newer version opened this data folder and upgraded it, and this one can't read it. Use the version it names, or a newer one; or choose another folder for Wavescribe's data (`--home`, or `WAVESCRIBE_HOME`). Nothing in the folder was changed. The newer version kept a copy of the data as it was before, `data/wavescribe.schema-<N>.db`: to go back to this version with it (without what was heard since), stop Wavescribe, move `data/wavescribe.db` (with its `-wal` and `-shm` files) into another folder, and rename the copy `data/wavescribe.db`. |
| The header says a file *can't be read* | A file you edit by hand (`config/stations.toml`, `config/alerts.toml`, `config/models.local.toml`) has a mistake on the line it names. Wavescribe started without what that file holds (for alerts.toml, with the example's alert rules instead) and left the file as it is: correct that line, then start Wavescribe again. |
| Health says a file *was damaged* and a copy is kept | A file Wavescribe writes itself couldn't be read, so it was moved aside under the name given (`config/ui.damaged-<date>-<time>.toml`, say) and started afresh. For `config/ui.toml` that means the page's settings start again: the terms of use and every confirmation are asked again, never assumed. The copy is there to look at; delete it when you don't need it. |

### A receiver is plugged in but Wavescribe doesn't show it

**Wavescribe looks by itself.** While no receiver is set up, Radio asks USB every few seconds
which receivers are plugged in. One you plug in shows within about 10 seconds: *A USB receiver
is plugged in, not in use yet*, with **Use it**. There is nothing to press first. In **My setup**
and the first start's receivers step, a line says *Looking for receivers* while it looks. A
receiver already set up that was unplugged starts again by itself when it's plugged back in.

If it doesn't show, go through these in order:

1. **Plug it straight into the Mac.** Take out any hub, and try one receiver on its own. A
   receiver with a USB-C plug goes straight into a USB-C port; one with a USB-A plug needs an
   adapter that carries data, not one made only for charging. Try another port.
2. **Check that the Mac sees it.** Radio says which it is. When the Mac itself sees no receiver
   on USB, *No receiver is plugged in* goes on: "If one is plugged in, the Mac itself doesn't
   see it: check the plug, the adapter or the hub." When the Mac sees one that Wavescribe can't
   reach, Radio says "The Mac sees a receiver, but Wavescribe can't reach it", and why (step 5).
   To check by hand, hold Option, open the Apple menu and choose **System Information**, then
   **USB** in its list: a receiver of this kind is a device whose Vendor ID is 0x0bda and
   Product ID 0x2838 or 0x2832, often named *RTL2838UHIDIR*. In Terminal, this prints at least
   one line for each receiver the Mac sees:

   ```sh
   ioreg -r -c IOUSBHostDevice -l -w0 |
     grep -iE '"idProduct" = (10290|10296)$|"USB Product Name" = ".*(RTL28|RTL-?SDR)'
   ```

   - If the Mac doesn't see it, Wavescribe can't either: it's the receiver, the cable, the
     adapter, the hub or the port. Try another port or cable, and the receiver on another
     computer.
   - On a Mac laptop, macOS may ask whether to allow the accessory to connect: allow it.
     System Settings → Privacy & Security → *Allow accessories to connect* sets when it asks.
     Then unplug the receiver and plug it in again.
3. **Several receivers need power.** Each one draws power from USB. A hub with no power supply
   of its own may not give enough for more than one: use a hub with its own power supply, or
   plug the receivers into the Mac.
4. **Another program may hold it.** Only one program can use a receiver at a time. One held by
   another program is listed, with what holds it, but can't be used until that program lets
   it go. Close other radio programs, and stop any `rtl_fm`, `rtl_tcp` or `rtl_power` left
   running.
5. **Read what Wavescribe says.** When it can't ask USB which receivers are there, Radio says
   so instead of *No receiver is plugged in*: "Wavescribe couldn't ask USB for receivers", or
   "The Mac sees a receiver, but Wavescribe can't reach it", followed by the reason:
   - *the receiver listing took longer than 3 seconds*: look again in a moment;
   - *the radio tool stopped unexpectedly*: the radio tool crashed;
   - *a part of the radio tools is missing*: the rtl-sdr library isn't installed properly;
     `brew reinstall librtlsdr`;
   - *macOS didn't let it reach USB*, or *another program holds it*: see step 4;
   - *the radio tools don't find it*, or *the listing tool failed*.

   The radio tool's own words are under **Details**: report them if nothing here helps.
   `uv run wavescribe doctor` in Wavescribe's folder lists the receivers macOS sees.

### Check a receiver's setup

A receiver that shows but hears nothing, or less than you expect, is checked in one go: **Check
Receiver A** (under *Check it*) beside the receiver in Radio → **My setup**, or in Terminal
`uv run wavescribe doctor --receiver a` (its id; `--receiver all` checks each one). On the page
it says first how long it takes and which stations stop meanwhile, then shows each step as a
question with its short answer, with **Stop the check**; at the end one line, or the first
problem with what to try, and the numbers folded away. It goes through these in order (after a line on one of your stations it still goes on to the last) and stops at the first
that is wrong, saying what to do:

1. **Does the Mac see it** on USB?
2. **Can Wavescribe open it?** If another program has it, it says which.
3. **Which tuner** it has, and what it tunes.
4. **Does it hear FM radio?** Radio stations are always on the air, so a receiver that finds
   almost none has a problem. It says which is likeliest: the gain set too low or too high, no antenna
   connected (or a broken cable or adapter), strong noise near the antenna, an antenna not made
   for FM, an antenna indoors, a bad cable from a splitter, or an antenna that picks up little.
5. **Is it overloaded** by a very strong transmitter nearby? Then lower its gain, move the
   antenna, or use a filter for the strong signal's band.
6. **Its own interference**: whether the receiver's own signals sit on one of your stations.
7. **Antennas shared** among several receivers, and what that means for the others.

It takes the receiver away from its stations for about 15 seconds and starts them again
afterwards; nothing is played. Tell Wavescribe which antenna each receiver has (**Choose its
antenna** beside it in Radio → **My setup**): the check then says more. [Radio](RADIO.md#checking-a-receivers-setup)
explains how each step decides.

## Removing Wavescribe

Almost everything Wavescribe puts on your Mac is inside its folder. Settings → **Storage and
privacy** → **Remove Wavescribe** lists what it keeps and where, with the room each takes; the
page itself deletes nothing. Remove things in this order: the first two steps use Wavescribe's
own commands, so run them in its folder before deleting it. To see how much room a folder takes,
use `du -sh` with its path, e.g. `du -sh ~/.cache/uv`. If you ran Wavescribe with `--home` or
`WAVESCRIBE_HOME` set ([COMMANDS.md](COMMANDS.md)), that folder holds its `data` and `config`
instead: remove it as in step 3.

1. **The background service**, if you installed it: `uv run wavescribe service uninstall`
   stops it and removes its login item from `~/Library/LaunchAgents`.
2. **The models.** `uv run wavescribe models remove --all` lists every model that is installed,
   with the room it frees and where it is, asks, then deletes them and says how much it freed.
   Models from Hugging Face are in its cache, `~/.cache/huggingface/hub`, which other programs
   use too: only what Wavescribe downloaded goes, and a file another program also uses stays.
   The others are in the `models` folder. To remove one model, name it, as
   `uv run wavescribe models list` shows it:
   `uv run wavescribe models remove whisper-large-v3-turbo`, or **Remove…** on its row under
   Settings → **Languages**. While `wavescribe serve` runs, the command goes through
   it and refuses a model a running station uses, naming the stations.
   If no other program on this Mac uses Hugging Face models, the whole `~/.cache/huggingface`
   folder can go.
3. **The Wavescribe folder** you unzipped or cloned holds the rest: `data` (what was heard, the
   audio kept, alerts, logs, the licences you accepted), `config` (your stations, alerts and
   settings), `models` and the hidden `.venv` (its Python libraries). Keep `data` and `config`
   somewhere else if you may come back. Then delete the folder in the Finder, or with
   `rm -rf` and its path.
4. **uv's caches.** `~/.cache/uv` holds the libraries uv downloaded and `~/.local/share/uv` the
   Python it installed. Other projects that use uv share both. `uv cache clean` empties the
   first and `uv python uninstall --all` removes the Pythons in the second; with uv itself
   going too, delete both folders.
5. **The Homebrew packages:** `brew uninstall ffmpeg uv librtlsdr`. Other programs may use them,
   ffmpeg most often: `brew uses --installed ffmpeg` lists the Homebrew packages that need it,
   and `brew info ffmpeg` shows its size. Leave a package installed when you're not sure.
6. **onnxruntime's folder.** Wavescribe switches off the telemetry of onnxruntime (the library
   that runs the speech detector), so it doesn't create
   `~/Library/Application Support/Microsoft/DeveloperTools/.onnxruntime`. If that folder is
   there and no other program on this Mac uses onnxruntime, it can be deleted.

## Questions

**Does it send anything over the internet?** Not unless you choose it. There's no telemetry,
and every model runs on your Mac by default. The internet is used only for downloads you start,
internet stations you add, webhooks or other machines you set up yourself, and an online service
you choose for the assistant ([MODELS.md](MODELS.md#run-a-job-somewhere-else)). That service
gets broadcast radio's words, and another kind of radio's only after you turn it on and confirm
that kind.

**Which languages?** Speech: Parakeet covers most European languages and Whisper about 100 in
all. Translation: Qwen3.5 handles most widely spoken languages. A station's language is a
setting ([MODELS.md](MODELS.md)).

**How accurate is it?** Good on clear speech such as news; worse on music, phone-ins and weak
signals. Translation is usually natural, but it can slip. Use alerts as a prompt to listen and
check, not as the only source for a safety decision.

**Can it work with no internet at all?** Yes, once set up and with an SDR receiver: FM radio
reaches the antenna even when power and phone networks are down elsewhere.

**Is it legal?** Broadcast radio is meant for everyone. Other radio depends on where you are:
see the README's *Using it responsibly* and [RADIO.md](RADIO.md#the-law-where-you-are). This
isn't legal advice.

**Can other programs or AI agents use it?** Yes: a live text feed, webhooks and remote stations
([FEED.md](FEED.md)), and experimental agent tools, an MCP server and JSON output
([AGENT_TOOLS.md](AGENT_TOOLS.md)).
