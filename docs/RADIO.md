# Radio: finding stations and listening to any frequency

With a radio receiver (SDR), such as an RTL-SDR dongle, Wavescribe can find what is on the air where
you are, name FM stations from what they broadcast about themselves, and turn any frequency into a
station that is transcribed, translated and watched by your alert rules. Everything happens on your
own machine, from your own receptions: no station list is downloaded.

> **You're responsible for how you use radio.** Broadcast radio is meant for everyone. Other
> radio (walkie-talkies, aircraft, ships, radio amateurs) is often protected by law: where you
> are, listening to it, keeping what is said or passing it on may be restricted or forbidden.
> Check your local rules before you tune it. Wavescribe only receives. It has no digital
> decoder. See [The law where you are](#the-law-where-you-are).

What the Radio page does can also be done from a terminal or a program. The `wavescribe radio`
commands scan, tune, look around (`radio look`), hear, move, show the plan and add its finds,
confirm, set a receiver's role and set one aside ([COMMANDS.md](COMMANDS.md#wavescribe-radio)).
The antennas and a receiver's check go through `wavescribe api` with a token, by the operation's
name, as everything else the page does: `wavescribe api list-antennas`,
`wavescribe api check-receiver a` ([API.md](API.md), [COMMANDS.md](COMMANDS.md#wavescribe-api)).
The routes this guide names are the API's (`/api/v1`); API.md says which token each needs.

## Your first receiver

**With no receiver set up**, Radio opens on *The radio around you*: what a receiver lets
Wavescribe hear, and a line saying what is true now (none is plugged in; one is plugged in and
not in use yet, with **Use it and show it here**; or why Wavescribe can't reach one). **What to
get** says what to buy (a receiver sold as RTL-SDR with its small antenna, about €40 to €60;
[HARDWARE.md](HARDWARE.md#what-to-buy)), **Set up my radio** opens Radio → **My setup**, and
**Meanwhile: stations from around the world** opens Internet.

Plug in a small USB radio receiver (sold as RTL-SDR; this page calls the stick itself a
*dongle*) with an antenna and open **Radio**. With no receiver set up yet, it says a USB
receiver is plugged in and not in use yet: **Use it and show it here** makes it Receiver A,
tuned to the FM band at a gain of 30 dB. **Radio → My setup** lists the USB receivers plugged in
that aren't in use yet, each with its own **Use it** (once a receiver is set up, they show under
**Add a receiver** by themselves; **Look again** reads the list again, and **Add a receiver by
its serial number** is for one the list doesn't show). A receiver's **Details** there change its
centre and gain, its width (sample rate) and frequency correction under *Advanced*, and **Test
the antenna** shows its live spectrum. Listing the dongles opens none of them, so a running
station is never disturbed. Each listed dongle has its USB maker and product strings
(`vendor`, `product`) and `name`, how people write it ("RTL-SDR Blog V4" for `RTLSDRBlog`,
`Blog V4`); the page, the commands and `doctor` show the name. In a stations file, a
receiver is a `[[device]]` with an `id` and the dongle's `serial` (docs/HARDWARE.md).
Messages, the `radio` commands' output and the logs (the terminal's and
`data/logs/wavescribe.jsonl`) name a receiver by its id (`receiver A`, `"device": "a"`), never
by its serial, so you can paste them anywhere; a dongle no receiver uses, a scan while it runs,
and a serial in what `rtl_sdr` or `rtl_power` says show only its last digits (`…1234`). The full
serials are under each receiver's **Details** in **Radio → My setup** and in `wavescribe doctor`.

**When no receiver shows.** A listing that fails is never taken for "no receiver plugged in", and
Radio says whether macOS itself sees a receiver. Beside `dongles`, `GET /api/v1/radio` (with
`dongles=true`, or while no receiver is set up) and `GET /api/v1/receivers?scan=1` give:

- `listing`, only when the listing failed: `{"error": "<plain reason>", "detail": "<line>"}`.
  `detail` is the first line of the tool's output that says it ("" if it said nothing). The
  reasons: `the receiver listing took longer than 3 seconds`; `a part of the radio tools is
  missing; reinstall Wavescribe` in a packaged build, elsewhere `a part of the radio tools is
  missing; the rtl-sdr library isn't installed properly` (a library the tool needs can't be loaded);
  `the radio tool stopped unexpectedly` (it crashed: `detail` names the signal, such as
  `SIGSEGV (signal 11)`, then what it said); `macOS didn't let it reach USB` (libusb was
  refused); `the listing tool failed` (anything else, such as no output, or a dongle counted but
  not one of its names readable).
- `usb_seen`: how many RTL-SDR dongles macOS itself sees on USB, receivers set up included, known
  by their USB ids or by a name with RTL28 or RTL-SDR in it; null where that can't be told (not
  macOS). It comes from the reading of the USB registry the view already makes for
  `held_elsewhere` (nothing opened, read again at most every 3 seconds).
- `usb_held`: for each of those dongles that neither the listing nor a receiver accounts for,
  what holds it (`held_elsewhere`'s shape).

`GET /api/v1/receivers` also gives `mac_app`. Where no dongle is offered, Radio's first
screen says:

- macOS sees none: "No receiver is plugged in. Plug one in and it shows up here within a few
  seconds. If one is plugged in, the Mac itself doesn't see it: check the plug, the adapter or
  the hub." (where macOS can't tell, the second sentence is "Plug one in and it shows up here
  within a few seconds, ready to use in one press.", as before).
- macOS sees one: "The Mac sees a receiver, but Wavescribe can't reach it: <reason>.", the
  reason being the listing's, else "another program holds it (sdrpp)", else "the radio tools
  don't find it".
- the listing failed, and macOS sees none or can't tell: "Wavescribe couldn't ask USB for
  receivers: <reason>."

The tool's line is under **Details** below the sentence. My setup's first receiver says the
same: the first case after "Plug in a small
USB radio receiver…", the others in its place. The log says
`sdr_listing_failed` (with `reason` and `detail`) once for each new reason, and `sdr_listing_ok`
once when listing works again, never at every listing.

Where the radio tools themselves can't be found, the page says how to install them
(`brew install librtlsdr`). A packaged build carries its own tools, so there (`tools.mac_app` in the
radio view, `mac_app` in the receivers view) no screen shows a command: each says to reinstall
Wavescribe, and to report it if it happens again.

## My setup

**Radio → My setup** (`#/radio/setup`, or **‹ Radio** to go back) is what you have and what it
can hear. Beside it, a scale from the bottom of what the receiver tunes (24 MHz for most; 0.5 MHz
for one with an upconverter, marked at 1 and 10 MHz) up to 1766 MHz is lit where its antenna
should hear: in the receiver's colour, full where a band is likely, fainter where it
is possible, dark where it is unlikely; a band on it says why ([Tuners and
antennas](#tuners-and-antennas)). With more than one receiver, **Show the light for** chooses
which one it shows. With nothing set up yet, the page leads in three steps, and the second and
third can be done before any receiver is here:

1. **Your receiver** (later *What you have*): each receiver set up, with its tuner.
   - Its antenna: **Choose its antenna**, or **Change antenna** once one is set
     ([Choosing an antenna](#choosing-an-antenna)).
   - **Check it**, from its USB cable to its antenna ([Checking a receiver's
     setup](#checking-a-receivers-setup)).
   - **Details**: its serial, its stations, where it is tuned (its centre and gain; its width and
     frequency correction under *Advanced*; then **Apply**), **Test the antenna** (its live
     spectrum while no station runs), and *Its own signals*, which Wavescribe learns with the
     antenna off so scans leave them out (**Learn them once**,
     [Finding stations](#finding-stations)).
   - A receiver added on the page has **Remove** under its Details; one that isn't plugged in
     says so under its name, with **Remove** in sight and what that does to its stations.

   Receivers plugged in and not in use yet are offered here, each with **Use it**, and **Add a
   receiver by its serial number** is at the end ([Your first receiver](#your-first-receiver)).
   One whose serial another plugged-in dongle has too says so in place of Use it: "Shares its
   serial with another receiver: give each its own first (hardware guide)." Wavescribe opens a
   dongle by its serial, so it can't tell those two apart; **Use it** comes back once each has
   its own. **Use it and show it here** on Radio likewise uses only one with its own serial.
2. **Your antennas**: every antenna you said you have, on a receiver or not yet, each with what
   is likely with it. **Say which antenna you have** adds the first, **Add another antenna** the
   next. An antenna whose length isn't said shows, here only, the line asking for it; that line
   opens the antenna at its length.
3. **Where you are**: the region whose band plan names the bands and decides what kind of radio
   a frequency counts as ([Band plans and regions](#band-plans-and-regions)).

What each receiver is for (looking around, writing your stations, or both) is chosen at the
first run or with `wavescribe radio role` ([What each receiver is for](#what-each-receiver-is-for)).
Setting a receiver aside, and using it again, is on Radio ([Setting a receiver
aside](#setting-a-receiver-aside)).

### Choosing an antenna

**Choose its antenna**, under a receiver, opens *Which one looks like yours?* (from Your
antennas, *Which antenna do you have?*): each kind drawn to scale beside a person or a hand, with a
strip under it of what is likely with it. Pointing at one lights the scale with it, before anything
is saved, with a thin line for what the receiver has now. Choose the one that looks like yours (for
some, *Which one is it?* asks which of a few alike), then say what you know of it: how long it is or
how far it is pulled out, where it stands (indoors, at a window, outdoors or on a roof), whether a
filter is built in, the range printed on it, metal-coated windows or chargers near it, and a name if
you like. A magnetic whip's length or a printed range can be left empty, and the filter answered
*Not sure*. **Use this
one** saves it; **Close and keep the antenna as it was** leaves it. An antenna you added before is
under **Yours**, ready to put on another receiver.

## Tuners and antennas

**The tuner.** Beside its RTL2832U chip, every dongle has a tuner chip, and the tuner sets what
the receiver tunes and the gain steps it takes. The first time Wavescribe opens a dongle, the
rtl tool that opens it names the tuner (`Found Rafael Micro R828D tuner`): `rtl_sdr` for a
station, a waterfall or reading RDS, `rtl_power` for a scan or a look around. Wavescribe keeps
that for the dongle's serial while it runs, and never opens a dongle only to ask.

| Tuner | Tunes | Gain steps |
|---|---|---|
| R820T, R820T2, R828D (most dongles, the RTL-SDR Blog V3) | 24–1766 MHz | 0.9 to 49.6 dB |
| The same in an RTL-SDR Blog V4 or V4L | 0.5–1766 MHz ([Medium wave and shortwave](#medium-wave-and-shortwave)) | 0.9 to 49.6 dB |
| E4000 | 52–1100 and 1250–2200 MHz | 1.5 to 42 dB |
| FC0012 | 22–948 MHz | 7.1 to 19.2 dB |
| FC0013 | 22–1100 MHz | 5.8 to 19.7 dB |

Once a receiver's tuner is known, tuning it outside those ranges (by hand, a frequency added as
a station, a scan, a move) is refused, naming the tuner: "the receiver's E4000 tuner doesn't
tune 1100 to 1250 MHz: it tunes 52 to 1100 and 1250 to 2200 MHz". Until its dongle has been
opened once, and with a tuner not in the table (the FC2580), a receiver counts as *not
checked* and is taken to have an R820T. The stations file is read before any dongle is opened,
so its frequencies are checked against what some receiver Wavescribe knows reaches: 0.5 to
2200 MHz.

### Medium wave and shortwave

*(Experimental.)* The RTL-SDR Blog V4 and V4L have an upconverter built in, which takes them below
24 MHz: they tune 0.5 to 1766 MHz. Wavescribe tells one by the line librtlsdr prints as it opens it
(`RTL-SDR Blog V4 Lite Detected` for the V4L, `RTL-SDR Blog V4 Detected` for the V4), whatever
tuner it names (a V4L names an R820T). Any other receiver tunes 24 MHz and up: tuning one lower is
refused (code `not_reached`), naming its tuner, and a station below 24 MHz waits for a receiver
that reaches it. What a receiver said is kept in the home (`data/tuners.json`), so every command
knows it from then on, and each open says it again: a dongle swapped in with the same serial is
the one there from its first open. Until a receiver has been opened once, it counts as one that
doesn't, and the refusal says a check of its setup reads its tuner; `radio scan`,
`radio spurs`, `radio bands`, `radio tune` and `listen sdr:…` open it for a moment to read it
first, unless another program has it or it is set aside.

- **Two paths, switched at 28.8 MHz.** Below it the signal goes through the upconverter; from
  28.8 MHz up it doesn't. A receiver's window stays on one side: sweeps run on each side, walks
  and a station's place stay on the frequency's side, and a move, or a centre set through the
  API, whose window would cross 28.8 MHz is refused (code `path_switch`).
- **AM only.** Medium wave (9 kHz apart, 10 kHz in the Americas) and the shortwave broadcast
  bands, 120 m to 11 m, are AM. Amateur, marine and aircraft radio there mostly talk in single
  sideband (SSB), which Wavescribe doesn't demodulate yet: their bands say "Voices here are sent
  in a way that can't be turned into speech here yet (single sideband): you'll hear a garbled
  hiss, not words." A station kept there, the hand tuner and the ear carry the same note
  (`note`).
- **Listened to for a moment as AM, never single sideband.** A find on medium wave or in a
  shortwave broadcast band is [listened to for a moment](#listening-for-a-moment) as AM, on
  the band's own AM channel (9 kHz wide; 10 kHz on medium wave in the Americas). A find in a
  single-sideband band (amateur, marine and aircraft radio below 30 MHz) never is: heard as
  AM, its hiss could be taken for speech. Its ladder says the
  single-sideband note instead, and asking for a moment there is refused (code `ssb`).
- **The squelch open.** Hear it starts with the squelch open on medium wave, shortwave
  broadcasting, the single-sideband bands and digital bands, as an ordinary radio plays: hiss
  between stations, a weak station under it, a garbled hiss where voice is single sideband. Its
  Details choice wins. The hand tuner (`/api/v1/radio/hand/{id}`) starts the same way. A station
  kept there, or made from the hand tuner, keeps its own squelch, so hiss never goes to the
  transcriber.
- **Scans.** A scan of a medium-wave or shortwave band goes as low as its receiver reaches; a
  scan of everything covers 24 to 1766 MHz, and a look around doesn't go below 24 MHz yet. On
  medium wave a scan offers nothing found yet: go to a station by its kHz and add it. In a
  shortwave broadcast band, taken in through an upconverter, a find is a signal to hear first,
  never proposed as a station; CB and the amateur bands are offered as anywhere else
  ([Stations you can add from here](#stations-you-can-add-from-here)).
- **Typing a frequency.** Frequencies are in MHz: 1.44 is 1440 kHz. On Radio, Go to and the bar's
  frequency also take a unit: `1440 kHz` or `1440k`. A bare number is MHz wherever some receiver
  could tune it, 0.5 to 2200 MHz (an E4000 reaches 2200); where its digits name a medium-wave or
  shortwave broadcast channel in kHz, Go to and the bar also offer that, with **Go there**. In the
  bar while it shows kHz, a bare number is kHz where a receiver here reaches that, else MHz (94.1
  goes to 94.1 MHz); where neither is in reach, the bar says so. The commands and the API take
  MHz. On Radio, a place in a medium-wave or shortwave broadcast band is headed by its kHz alone
  (*6070 kHz*); elsewhere below 30 MHz by its MHz with its kHz beside.
- **On Radio.** Medium wave and shortwave are drawn wherever a receiver here reaches them, and
  Hear it's arrows and the bar's step go through shortwave by its raster. A medium-wave or
  shortwave band no receiver here reaches says what it takes: one with an upconverter, such as
  an RTL-SDR Blog V4. The antenna picker, for a receiver that reaches that low, names a long wire strung outside
  as the one to have there.
- **Gain.** A receiver has its own gain (`gain_db`), set under its Details in **Radio → My
  setup**. Whatever a receiver takes in through its upconverter (a V4 tuned below 28.8 MHz: by
  hand, a station, a move, a scan or a look around) runs at the lower of that gain and the
  band's `gain_db`, unless a gain is given for that tune or station (`--gain` on the command
  line counts); resuming after a pause keeps a gain given there, else goes back to that lower
  figure. Anywhere else the receiver's own gain applies: on a V4 from 28.8 MHz up, and on a
  receiver without an upconverter whatever it tunes (CB on an R820T, say). A V4 that hasn't said
  yet what it is (its first open in a home), tuned from 24 to 28.8 MHz, starts at its own gain;
  as soon as that open says it is a V4, it starts again at the lower figure, with a moment's gap
  in its sound, and is known as a V4 from then on. A scan across 28.8 MHz runs at one gain, that
  of the side most of its range lies on. The band figures are 19.7 dB on medium wave and 8.7 dB
  on shortwave and the rest of HF, measured through one V4 Lite's upconverter with a short
  outdoor wire, where they don't clip: a starting point. A gain given there to the hand tuner
  (`POST /api/v1/radio/hand/{id}`) is used for that tune; kept as the receiver's `hf_gain_db`
  when a station is kept from it (`hf_gain_db` can also be set under its `[[device]]` in the
  stations file), and keeping a station asks first when the receiver runs others at another
  gain. Through its upconverter, with no gain given there, a receiver that overloads steps its
  gain down by itself: when more than 0.1 % of its samples sit at the converter's limits for
  about 5 seconds, it goes to the next lower step of its tuner's own gain table, with a moment's
  gap in its sound, and waits a minute before another step; it stops at the table's lowest step,
  and never raises the gain by itself. Clipping that comes and goes, as a fading station's does,
  counts as one overload until about a second passes below that share. The lowered gain lasts
  while the receiver stays open where it is, with the same settings. Tuned elsewhere, with its
  settings changed, closed (nothing uses it any more), or with Wavescribe started again, it goes
  back to the figure above. It is never written to the stations file, not even by a station
  added from the hand tuner, which keeps only a gain you gave; and a gain you give there is
  never stepped. Each step is a line in [what happened on the
  radio](#what-happened-on-the-radio) (`gain_lowered`, with the gain it went down to), which
  `radio events` and `GET /api/v1/radio/events` give; the Radio page's map doesn't draw these
  lines yet. A receiver's `gain_in_use_db` is the gain it runs at now, and `gain_capped` says
  why it is lower than its own ("Lower than this receiver's gain, which overloads it on this
  band.", or "Lowered: the receiver was overloading." with `gain_lowered` true), else null;
  under its **Details** in **My setup**, the gain field says the gain in use where it differs,
  and why. What suits depends on the antenna and the hour, as these bands change from day to
  night. When the receiver overloads (strong stations bleed into each other, or its Details mark
  it *overload*), lower the gain, use a shorter antenna, or put an attenuator in its cable;
  raise the gain when only noise comes.
- **The antenna.** One made for higher bands can bring in a strong shortwave station, and
  My setup shows those bands as possible at most. A long wire outside or a loop is made for them
  ([the kinds](#tuners-and-antennas)), connected straight to one receiver.
- **Without words.** An AM station that is only noise gives no text, because the voice detector
  passes nothing. A station below 30 MHz needs a real antenna before there is any text at all. On a
  weak station with the language left to be detected, noise between words can still come out as
  words that weren't said: give the station its language.
- **What was tested.** Tested on one RTL-SDR Blog V4L in the evening, with a few metres of wire
  added to a telescopic whip: two strong shortwave broadcasters came out as text; weaker ones gave
  fragments or nothing. What is on the air changes within the hour: a signal found earlier can be
  silent later. Never tested: a plain V4, daytime, a long wire outside connected straight to the
  receiver, and medium wave as text (its stations were seen, none was transcribed). The V4 is known
  from its maker's description and librtlsdr. Long wave (below 0.5 MHz) isn't reached; the V3's
  direct sampling and outside upconverters aren't supported yet.

**The antenna.** What a receiver hears depends on its antenna, and on where it stands, as much
as on the dongle. Tell Wavescribe which antenna feeds each receiver and where it is, and for
each band of your region it says how likely that band is to come in: **likely**, **possible**
or **unlikely**, each with one line saying why. An antenna informs and never forbids: a receiver
is tuned anywhere its tuner reaches, whatever its antenna. On the page: **Radio → My setup**,
*Choose its antenna* under the receiver. There each band of the receiver's scale is lit in the
receiver's own colour, full where it is likely, fainter where possible, and dark where unlikely;
a tap on a band gives its line. While you pick an antenna, the scale shows what it would give
before it is saved (`antenna_reach`, below). A length can be left empty: rabbit ears and a rod
are then taken at their usual length, and a magnetic whip is judged over the lengths whips are
sold in (below). The page also takes the antenna's built-in filter,
the range printed on it and metal-coated windows near it (`filtered`, `range_mhz` and
`coated_glass` below). In a stations file:

```toml
[[antenna]]
id = "balcony"
name = "On the balcony"   # optional
kind = "dipole"           # one of the kinds below
size_cm = 52              # rabbit ears: each arm, 10 to 100 cm; a rod: 15 to 150 cm;
                          # a magnetic whip: 5 to 150 cm
place = "outdoors"        # indoors, window, outdoors or roof, as you say it; never measured
chargers_near = false     # chargers and power supplies near an antenna make noise it hears
# filtered = true         # an aircraft-position stick or a 1090 MHz rod: a filter is built in
# range_mhz = [850, 6500] # a log-periodic aerial: the range printed on it
# coated_glass = true     # the windows near it are metal-coated (energy-saving glass)

[radio.receiver.a]
antenna = "balcony"       # several receivers may name one antenna (through a splitter)
```

Only `id` and `kind` are needed; everything else has a default. With no `size_cm`, rabbit ears
are taken at 52 cm an arm and a rod at 75 cm. A magnetic whip has no usual length, so nothing is
shown as tuned until you say it, and each band is judged at every length such whips are usually
sold in, 10 to 150 cm: *likely* only when even the worst of them leaves it likely, *possible*
when some lengths do (`score` is then the worst length's, or null where some length has no
number). Strong stations such as FM come out likely that way outdoors and by a window. Any
length from 5 cm may be said, such as a 7 cm whip for 1090 MHz, and is judged at that length.
With no `place`, nothing is taken off for walls. With no
`filtered`, a kind that only sometimes has a filter counts as having none; an active patch and a
dish count as having one. With no `range_mhz`, a log-periodic aerial is near its usual printed
ranges but tuned for none of them.

**What the levels are, and what they aren't.** They are an estimate from the antenna's kind, its
length and where it stands. They are not a measurement and never say that a station is there:
what is on the air near you, the walls and the height decide that, and a look around shows what
a receiver really hears. What goes into them:

- **The antenna.** Rabbit ears, a telescopic rod or a magnetic whip is tuned around the frequency
  it is a quarter wave of, f = 7500 / length in cm (MHz): 75 cm for FM, 52 cm for the 2 m band,
  17 cm for 433 MHz. It works again near three times that frequency and badly near twice it.
  What a mismatch loses is worked out from the impedance of a thin wire into the receiver's
  50 Ω (a rod is half of rabbit ears twice its length). A kind made for fixed bands keeps them;
  outside them nothing can be said without measuring, so it gets a coarse level and no number.
- **The noise from outside.** Below about 200 MHz the noise of a built-up area (ITU-R P.372) is
  louder than the receiver's own, so a poorly matched antenna costs little there; higher up,
  where the receiver's own noise is what's left, it costs nearly all of its loss.
- **The band.** Strong stations such as FM, DAB, TV and mobile networks come in on almost any
  antenna, so they are never below *possible* unless the antenna has a filter that keeps them
  out. Walkie-talkies, small devices and CB are heard by how near they are, so never above
  *possible*. Satellite signals need open sky.
- **Where it stands.** Inside a brick or concrete home, expect roughly 7–15 dB less than outside;
  Wavescribe takes 9 dB below 300 MHz and 8 dB above, 5 dB by a window, and 20 dB more behind
  metal-coated glass (the middle figures of ITU-R P.2109, Report ITU-R P.2346 and
  ITU-R P.2040). That moves a band with little to spare down a level and leaves strong broadcast
  alone. Height and a clear view toward the transmitters matter about as much as walls, and
  more than the antenna's type.

Each band also has a `score`: about how many dB the band has to spare with that antenna there
(6 or more is *likely*), or null where no number can be given.

How much strong broadcast has to spare, 40 dB, was measured: the strongest FM stations stood 38
to 41 dB over the noise with an RTL-SDR Blog V4 and its kit whip indoors. These figures are
judgement, with no published or measured source behind them:

- the same 40 dB for digital radio, TV and mobile networks; 13 dB for aircraft, ships,
  repeaters and business radio (and for low-power radio, which is never above *possible*);
  7 dB for satellite signals; 6 dB to spare as *likely*;
- the receiver's own noise, 6 dB (between the R820T's datasheet figure and informal
  measurements of an RTL-SDR Blog V4);
- below 30 MHz, an antenna not made for it at most *possible*: an indoor antenna for FM has
  brought in a strong shortwave station, but nobody has measured one doing it as a rule;
- an element counted as tuned within 3 dB of an antenna made for the frequency and near within
  10 dB, a 2 mm radius for its tube, and no number past three and a half times its frequency
  or within about 10 % of twice it;
- a magnetic whip with no length said judged over 10 to 150 cm, the lengths such whips are
  usually sold in;
- a rubber stick 6 dB below a full-length antenna (informal tests put it 5 to 9 dB below),
  and near down to 65 MHz;
- the white sticks', the 1090 MHz rod's and the helix's bands a few per cent wider than the
  service they are for; the discone tuned over the middle of its maker's range; the wire T for
  FM near 60 to 250 MHz and the flat panel near 170 to 470 MHz; a log-periodic aerial near up to
  1.3 times the top of its printed range.

The kinds, and the bands each suits, in MHz (*near*: it hears there, less well, by an amount
nobody can give without measuring):

| Kind (`kind`) | Suits | Near |
|---|---|---|
| Rabbit ears (`dipole`), telescopic rod (`rod`), magnetic whip (`whip`) | around 7500 / cm, and near three times that | between and beyond, by its length |
| Rubber stick (`rubber`) | 136–174, 400–470, about 6 dB below a full-length antenna | 65–136 |
| Wire T for FM (`fm`) | 87.5–108 | 60–250 |
| Long wire (`wire`), loop (`loop`): made for medium wave and shortwave | 0.5–30 | |
| Rooftop TV aerial (`yagi`) | 470–694 | 694–790 |
| Log-periodic aerial (`lpda`) | the range printed on it (`range_mhz`) | up to 1.3 times its top |
| Flat indoor panel (`panel`) | 470–694 | 170–470 |
| Discone (`discone`) | 100–1000 | 25–100, 1000–1766 |
| White stick: amateur 2 m and 70 cm (`glass-amateur`) | 140–150, 420–450 | |
| White stick: marine (`glass-marine`) | 150–168 | |
| White stick: aircraft positions (`glass-adsb`), may be filtered | 1040–1140 | |
| White stick: 868 MHz (`glass-868`) | 830–905 | |
| Small 1090 MHz rod (`a1090`), may be filtered | 980–1200 | |
| Active patch (`patch`), filtered; needs the bias tee's power | 1520–1700 | |
| Helix, for weather satellites (`helix`) | 136–139 | |
| Satellite TV dish (`dish`) | nothing by itself: only through its converter (LNB), powered with 13–18 V | |

Wavescribe reads neither aircraft positions nor satellite signals: they show on the spectrum,
and nothing more. The kinds are listed in `src/wavescribe/radio/antennas.toml`.

**From a program.** The page's own antennas and links go to `config/ui.toml`, laid over the
file's: an antenna with the file's id replaces it, and a receiver's link replaces the file's
(`antenna = ""` there: none). `POST /api/v1/radio/antennas` with `name`, `kind`, and where
they apply `size_cm`, `place`, `chargers_near`, `filtered`, `range_mhz` and `coated_glass` adds
one (its id is made from its name and stays; refused with code `kind`, `size`, `place`,
`filtered` or `range`), `POST /api/v1/radio/antennas/<id>` changes it, and `DELETE` removes
it, answering which receivers it fed (`unlinked`). `POST /api/v1/receivers/<id>` with
`antenna` (an id, or null) links a receiver; it retunes and restarts nothing.

Everything the page draws of antennas is worked out on the server, in two parts: the catalogue,
which changes only with the region and Wavescribe's version, and what depends on your antennas.

`GET /api/v1/radio/antenna_kinds` (read scope) gives the catalogue for the region in effect:

- `version`, which changes only with what is in it, and `region`;
- `antenna_kinds`: each kind with `key`, `name`, `group` (its group's name, such as *White
  fibreglass stick*) and `group_key`, `picture`, `looks`, `pointed`, `element` (`dipole`,
  `monopole` or null), `size` (`min_cm`, `max_cm`, `step_cm`, `default_cm`, `label`, and
  `assumed`: whether an antenna saved without a length is taken at `default_cm`; false for a
  magnetic whip, whose `default_cm` is only where a length starts), `filtered` (`no`, `maybe`
  or `yes`), `labelled_mhz`, `note`, `suits_mhz` and `weak_mhz`, `tuned_mhz`, `reach` for one at
  its usual length with the place not said, `set_cm` and `texts.tuned`. `set_cm`, for a kind
  whose length is set (each arm of rabbit ears, a rod or a whip), gives per band id the length
  to set: a quarter wave at the band's middle, f = 7500 / length in cm, to 5 cm from 30 cm and
  to 1 cm below, only for the bands it has that length for (null for a kind of fixed size);
- `antenna_groups`: kinds shown under one choice (the white sticks): `key`, `name`, `looks`,
  their `kinds`, and `reach` at the best any of them gives;
- `texts`: the lines said the same for every antenna: `strong`, `height`, `note` (how sure this
  is), `places` (by place, and `unsaid`) and `coated`.

`GET /api/v1/radio` gives what depends on your antennas, beside the kinds' fields it has
always had (`antenna_kinds`: `key`, `name`, `group`, `picture`, `size`, `suits_mhz`, `weak_mhz`,
`note`):

- `antenna_catalogue`: the version of the catalogue that goes with it; when it changes, fetch the
  catalogue again;
- `antennas`: each with what was said of it, the receivers it feeds, `origin` (`file` or
  `page`), `size_known` (false for an element whose length isn't said; null for a kind without
  a length), `suits_mhz` and `weak_mhz`, `tuned_mhz`, `reach` and `texts`;
- per receiver: `antenna`, `place`, `tuner`, `tuner_checked`, `tunes_mhz`, `gains_db`,
  `reach_mhz`, and with an antenna, `reach` and `tuned_mhz` within what its tuner tunes, and
  `texts`.

`reach` is one row a band of the region's plan: `{band, level, why, score, fit}`, `fit` saying
what the antenna is at that band (`tuned`, `near`, `off`, `deaf` behind a filter, `unknown` for
want of a length, null outside what the tuner tunes). `tuned_mhz` is the finer curve:
`[{lo, hi, fit}]` stretches where the antenna is `tuned` or `near`. An antenna's `texts` are its
own lines: `tuned` (the bands it suits) and `place` (what its place costs). `suits_mhz` and
`weak_mhz` are where it is tuned and near, as ranges; `reach_mhz` is the stretches of what the
receiver's tuner tunes that the antenna suits (`fit: "suits"`) or hears weakly (`"weak"`).

`GET /api/v1/radio/antenna_reach?kind=rod&size_cm=52&place=indoors` (read scope) gives the
same for an antenna not saved yet, as the picker previews it: `{antenna, reach, tuned_mhz, texts}`,
`antenna` with `size_known`. It takes `kind` and, where they apply, `size_cm`, `place`, `filtered`
(`true` or `false`), `range_mhz` (`470-790`), `coated_glass` and `receiver` (that receiver's tuner;
the usual one otherwise), and refuses what saving would, with the same codes.

### Checking a receiver's setup

**Check it**, beside each receiver in Radio → **My setup** (its button reads *Check Receiver A*),
walks one receiver from its USB cable to its antenna (a line on one of your stations still lets it go on to the last step) and stops at the first step that finds a
problem, with what to do about it. It takes the receiver away from its stations for about 15
seconds, says so before it starts, and starts them again after it. It asks nothing. While you
use that receiver yourself (a look around, listening by hand or hearing it) or while listening
is paused, its button is greyed out with the reason above it. Nothing is played: the check
sweeps FM broadcast with `rtl_power` (three short sweeps), and reads station names only when a
sweep found just one or two stations.

| Step | What it measures | A problem, and what it says to do |
|---|---|---|
| USB | whether macOS sees the dongle (its USB registry; nothing opened) | not seen: plug it in firmly, straight into the Mac or a powered hub, another port or cable |
| Open | the first sweep opening it | another program holds it (named); the radio tool is missing, can't find it or crashed (with the receiver listing's own words) |
| Tuner | the tuner librtlsdr names, its range and gains | its tuner doesn't reach FM broadcast |
| Hears | FM broadcast stations at the receiver's gain: 3 or more, or 2 names read (the look around's rule) | deaf, with the likeliest cause: gain too low or too high, a bad cable or splitter port, nothing connected, noise drowning the stations, an antenna not made for FM, indoors, or an antenna that picks up little |
| Overload | the same sweep with about 12 dB less gain | a very strong signal nearby overloads it: lower the gain (to the value it suggests), move the antenna, or a filter for the strong signal's band |
| Interference | its own lines (learnt with the antenna off, crystal and clock harmonics) on a station it keeps; its floor against its own is given | its own interference on a station |
| Shared | one antenna through a splitter, or one antenna among several receivers | the antenna works here but another receiver on it heard nothing |

How the cause of a deaf receiver is told: a sweep at 40 dB gain measures the noise floor (the
30th percentile of the band, the noise between stations) against the floor the same tuner shows
with nothing connected, measured on R828Ds (RTL-SDR Blog V4): −38.5 dB, three units within
0.2 dB of it. Within 3 dB of it the receiver hears only itself; 30 dB or more over it, with no
station standing out, is noise drowning the stations (a receiver with a good antenna stands about
20 dB over it, mostly weak stations, so a receiver that hears isn't called noisy). Where it
stands between them, the antenna you said it has (its kind, and whether it is indoors) picks the
cause. A receiver that hears at 40 dB but not at its own gain has its gain set too low (or, above
40 dB, so high that a strong signal overloads it); one that
another receiver on the same antenna heard through has a bad cable or splitter output. Tuners
other than the R820T family have no measured floor: their cause comes from the setup alone.

Overload is told by physics, not a level: less gain never makes a station clearer in a receiver
that isn't overloaded, so stations 3 dB or more clearer with about 12 dB less gain (the three
strongest there), or 4 or more stations more (and at least a quarter more), mean the strongest
signal's products were lifting the floor. An overload the receiver's own detector saw
while its stations ran counts too.

`GET /api/v1/radio/receivers/<id>/check` gives the last check (and `before`: the
stations it would stop, about how long, and why it can't run now, with a code), and `POST`
starts one (`DELETE` stops it; what it stopped starts again). Each step has an `id`, a `state`
(waiting, running, ok, problem, skipped), a `finding` code and the `numbers` behind it. In the
Terminal, `wavescribe doctor --receiver a` (or `--receiver all`) runs the same check: through
`serve` when it runs on this Mac, which stops that receiver's stations for it, else by opening
the receiver itself.

### Achievements

Beside **Earlier** in Read, under *Along the way*, six small firsts that Wavescribe notes by itself
as it checks them: the first line written down from one of your receivers, a station's own name
read off the air (RDS), two receivers writing within the same minute, amateurs talking, a first
translation, and a line written between four and six in the morning. Each shows when it was
reached, or what it takes. Only broadcast and amateur radio counts, never a kind that asks you
first; nothing sets one by hand, and they stay when old text is deleted. There is a count of the
firsts reached and nothing more: no points, nothing ranked. One
reached while the Radio page is open shows there for a few seconds as a quiet note at the right of
the row above the map ("Achievement: First words written"), longer while you point at it, with no
sound; pressing it opens Earlier at the achievements. The receivers' row on Radio says how many
are reached, of how many ("2 of 6"), before My setup; pressing it opens the same list. A program
reads them at `GET /api/v1/radio/achievements` with a `read` token, or with
`wavescribe api list-achievements`.

## Finding stations

On the page: **Radio** ([The Radio page](#the-radio-page)). The scale lists your region's bands
that a receiver here reaches, with how many signals were heard on each, and each receiver's
lane is a waterfall of what it hears, with a mark wherever it sees something: a broadcast
station, a voice on a channel, a carrier. Then:

- **Look around for me**, at the top of the map, sweeps the bands you choose with every
  receiver that is free, and names FM stations from their RDS ([Looking around](#looking-around)).
  Its first page, *Where shall I look?*, also says where you are, with the band plan as its
  detail: "Where you are · band plan for Europe (CEPT), from this Mac's region", with **Change it
  in My setup** (see [Band plans and regions](#band-plans-and-regions)).
- **Click a band** on the scale to read what it is, what is kept of that kind of radio, the
  antennas that suit it (rabbit ears and a rod with the length to pull them out to, as the
  antenna catalogue gives it for that band in `set_cm`, and the kinds it says are made for it), how likely it is with the lit
  antenna and why, and which receiver's window is on it. *What's here* lists everything heard on it, each with
  **Hear it** and **Add as a station** where that kind of radio allows; private radio
  (walkie-talkies, anything unlisted) only until Wavescribe stops, unless you keep its text
  ([What is found of private radio](#what-is-found-of-private-radio)).
- **Click a mark or a frequency** and **Selected** says how far it is identified, in the
  server's words ([How far a find is identified](#how-far-a-find-is-identified)): its name as
  the heading only once that is known (else "Found here"), the status ("Seen; not heard yet",
  "Confirmed"…) with what to try when it is unknown, and the four rungs, a rung still waiting
  greyed with why. Then **Hear it** and **Add as a station**
  ([Adding a frequency as a station](#adding-a-frequency-as-a-station)). For a find only a
  sweep saw, with no receiver on it, **Add as a station** is the main button, since adding it
  is what lets Wavescribe listen to it by itself and read its name, with **Hear it** beside it to
  listen yourself. Under them, a quiet **Stay here to learn more** · "B goes there and stays." moves a free receiver there to measure its shape, note when it is on the air
  and [listen for a moment](#listening-for-a-moment) for its name, its sound or a voice (the
  ladder's `stay_teaches`); where it can't or may not listen, it reads **Stay here to see its
  shape**. Where neither Add as a station nor Hear it is offered (digital radio), it is the one button.
  A quiet **Listen for a moment** asks a receiver already on it to listen now and says under it,
  as it goes, what it heard, or why it can't and the way out
  ([When you ask](#listening-for-a-moment)). Where it heard speech, the offer stands just above
  **Add as a station**: "Sounds like French. Add it as a station in French?", and Add opens with
  that language set; with no guess, "Speech heard. Which language is spoken?", and Add asks it.
  Nothing is added until you press Add. **Ignore** (it stays on the scale, just not
  announced: its hover says so) and, once ignored, **Ignored · Stop ignoring it** sit under it, and **Other finds lately** lists the latest
  others, each a click away. A name on a lane is the frequency followed by the ladder's few
  words ("98.3 · talk", "listening…"), or the name itself once one is sent or given; so are
  the rows of a band's What's here, a look's finds and the plan, the frequency alone where there
  are none. A phone's
  list shows the same under **At … MHz**, the ladder included, for a find that is only the
  detector's mark too. **Go to** shows any frequency you type. A click on a lane, a
  name or a dot on the scale hears it ([Point and hear](#the-radio-page)); a receiver moves by its handle.
- **Watch this band with C**, on a band whose channels talk now and then (walkie-talkies, 2 m,
  aircraft), turns whatever is said on any of its channels into text; see
  [Catching radio that only talks now and then](#catching-radio-that-only-talks-now-and-then).

What a look around finds goes to the same heard list as a scan from a terminal. On a phone, or
in a narrow window, Radio is a list, with Go to and Look around for me at its head. To scan one
band, or any range, from a terminal:

```sh
uv run wavescribe radio bands                 # the band plan for your region
uv run wavescribe radio scan a fm             # receiver `a`, the FM broadcast band, names from RDS
uv run wavescribe radio scan a airband --watch 5   # sweep again and again for 5 minutes
uv run wavescribe radio scan a 150:175        # any range, in MHz
uv run wavescribe radio scan a all            # 24-1766 MHz
uv run wavescribe radio scan a sw-49m         # a shortwave band, on a receiver that reaches it
uv run wavescribe radio heard                 # everything found here so far
uv run wavescribe radio rds a 98.6            # live RDS from one FM station
```

A scan works like this:

1. `rtl_power` sweeps the range and gives one power spectrum. The resolution follows the band:
   about a twentieth of an FM channel and a fifth of a narrow channel. The dongle sees a spike
   at the centre of each stretch it tunes, which hides whatever is right there; for narrow
   channels a second, shorter sweep with the dongle tuned elsewhere fills those spots in (about
   2 s more).
2. Signals are the peaks a margin (8 dB by default) above the local noise floor. Each is snapped
   to its band's channel raster (100 kHz for FM, 8.33 kHz in the airband, the PMR446 channel
   list), and the band plan says what it is.
3. For FM, a few seconds are recorded of each stretch of the band one receiver hears at once
   (about 2.1 MHz), and every station in it is demodulated at once. Its **RDS** gives the station's name, programme type and radiotext. A station counts once
   its RDS code (PI) has come twice, so noise on an empty channel never names or describes it.
   The first read waits up to 10 seconds for the receiver to open, as a sweep does. Where no
   sound came at all, those stations stay unnamed and the scan's warnings say so ("no sound
   came from the receiver while naming the FM stations at … MHz"); the log says `no_iq`.
4. Everything found goes to `data/radio/heard.json`, merged with earlier scans. A station not
   heard in a later scan is kept, marked with when it was last heard. Private radio is listed
   with the rest but, by default, held in memory only and never written
   ([What is found of private radio](#what-is-found-of-private-radio)).

A scan stops when you stop it, when listening is paused and when Wavescribe stops: its
`rtl_power` (or `rtl_sdr`, while it reads names) ends with it, so no dongle stays held.

**Watching.** Walkie-talkies, aircraft and amateurs talk now and then, so one sweep rarely
catches them. `--watch MINUTES` sweeps again and again, keeps the
strongest level each frequency reached, and counts how many sweeps each channel was busy in.
Real traffic comes and goes. A channel busy in every sweep is a beacon, a recorded weather
loop, or interference. To hear what is said as well, see
[Catching radio that only talks now and then](#catching-radio-that-only-talks-now-and-then).

**When the tuner can't tune.** Now and then a dongle's tuner fails to lock onto a frequency
(`[R82XX] PLL not locked!` from `rtl_power`), and what it reports there comes from somewhere
else. When the message names the frequency, those hops are left out of the scan: no reading,
no signals. The usual message names none, so the scan warns that what it found in the range may
be misplaced or missing (in the terminal, and with the scan's spectrum): sweep again. The same
message once at start-up, before the sweep, is the tuner calibrating itself and is harmless.

**A receiver's own signals.** Every dongle picks up a few signals of its own: harmonics of its
crystal (28.8 MHz on the RTL-SDR Blog V3/V4), and noise from the computer's USB. Disconnect the
antenna, then run `uv run wavescribe radio spurs a --learn` (or **Learn them once** under *Its
own signals*, in the receiver's Details on **Radio → My setup**). It sweeps in steps of about
5 kHz, fine enough to see narrow lines, in about a minute for the whole range. Lines seen in
both of two sweeps are kept for that receiver's serial (`data/radio/spurs.json`), and later
scans mark them and leave them out. Entries in `spurs.json` without a `bin_hz` were learnt in
steps of about 87 kHz, which hide narrow lines, and `radio spurs a` says so: learn them again. A signal that disappears when only the antenna is
disconnected comes in through the antenna: it is either real or interference near it. Narrow
lines that sit on multiples of 2.4 MHz are another receiver's clock; the scan marks them, the
page leaves them out as it does spurs, and `radio scan` lists them marked but counts them, and
spurs, apart from the signals it found.

**One program per dongle.** A dongle opens in one process at a time. A scan on a receiver
that runs stations (or the spectrum monitor) is refused as busy unless it asks to pause them;
then they pause for the scan and start again when it ends. On the page, learning a receiver's own signals names those stations first and asks
(**Pause … and learn**), and a look around takes only receivers that write no station. From a
terminal, `wavescribe radio scan` and `radio watch` need the receiver free. When `serve` or
another program has it open, the command says so at once, names the program where it can tell,
and exits with an error: look around from the page instead (Radio → **Look around for me**),
stop `serve`, or use another dongle. A
watch whose receiver stops sending says so when it stops and when it is back, and then exits with
an error too: it never reports a band it didn't hear.

## The Radio page

**Radio**, in the page's header, shows your receivers on a map of the radio where you are, from
24 to 1766 MHz (what an RTL-SDR dongle tunes), and from 0.5 MHz with medium wave and shortwave
where a receiver here reaches that low:

- **The scale** lists your region's bands, with how many signals your scans heard on each, and a
  handle per receiver marking the slice it hears at once (about 2.4 MHz).
- **The reach light** beside the scale shows one receiver's reach at a time, in its own colour:
  the receiver you chose above the map, else the first with an antenna. Each band is full where
  it is likely with that antenna where it stands, fainter where possible and dark where unlikely,
  as the server rates it ([Tuners and antennas](#tuners-and-antennas)); the letters above it say
  whose it is, and receivers on one antenna share one light ("A · B"). The other receivers' antennas
  show as thin marks in their own colours at its edge. The names of bands it rates lower fade
  with it (a band where something was heard, or the one chosen, stays bright). A band's why
  shows on hover, over its light or its name, and in its view once you choose it. It is an
  estimate, not a measurement: it never says a station is there, and what is caught on the air
  doesn't change it. One line above the map names the antenna on each receiver, with **Change** to
  [My setup](#tuners-and-antennas); what the lit one suits shows on the line's hover (where its
  length isn't said, the line asking for it is under **Your antennas** in My setup, once). Where
  none is chosen yet, the line says *Antenna on A: not chosen* with **Which one?** The light is on the
  desktop's dial only; a phone's list of bands has none.
- **Zoom** with **−** and **+** above the scale (or the keys − + and 0, Ctrl and the wheel, or a
  pinch): 2, 4, 8 or 16 times closer, around the band you chose, or around the frequency under the
  pointer. Zoomed in, the wheel or a drag scrolls along the scale and **whole** (or 0) shows all of
  it again. A receiver outside the part in view waits at its edge with an arrow; a click brings it
  into view. Zooming changes only what you see: no receiver moves. While a close-up is open,
  the keys and the wheel zoom the close-up instead, and the scale stays where it is.
- **What you hear**, while something plays, is marked with an arrow on the scale, and with a
  line and its frequency in its receiver's lane, over whatever the lane shows.
- **Point and hear.** Over a lane the pointer is the ordinary arrow, with a thin line across and
  the frequency there; over a find or a station it is the hand, and the label says what it is and
  what a click does ("Valley FM, 98.3 MHz · on the air now · click to hear", "seen here before",
  "digital radio: only noise"), and where the light rates the antenna weak for that band, "weak
  with …". Inside a window where its receiver doesn't hear a channel (too near its edge, or for a
  narrow channel on the spike at its centre) the label says "at the window's edge" or "at the
  window's centre"; a click there still hears it, on a receiver lent for it. Over the scale, a
  frequency no receiver tunes to says "no receiver reaches it". A click hears that place (on the band's step), or the find it is on or a few pixels
  from; a dot on the scale (10 px, hit from 24 px around it) hears its find. Either shows on the
  right too. A click while something plays replaces it. Where no receiver's window holds it, one
  that can tune there goes by itself, one that stops nothing first; one that would stop your
  stations, watches or alerts is asked for once ("Receiver A can hear … MHz, but going there
  stops …", **Listen here** or **Not now**, and **Don't ask again: always do this**, never
  ticked for you;
  **Borrow a receiver to listen or look** in Settings → Radio, under the band plan, *Ask each
  time* or *Always*, is the same answer, `radio.ear.take`), and goes back when you stop. Selected
  then says "You hear it on A · not kept" in one line (**Add as a station…** says the rest on its
  hover), and it follows what the listening bar tunes to, where it showed what played before. While it is lent, the bar says "Receiver A is here for now · 3
  stations paused", with **Keep receiver A here** and **Send it back**. Where only a receiver
  that is looking around or scanning reaches it, the same panel says how long it has left:
  **Listen when it's done** or **Stop looking and listen now**. A kind that asks first asks once,
  in the same panel. Anything else that keeps it from playing (listening paused, no receiver
  tunes there, a receiver held by another program) is said in the listening bar: no click is
  silent. A click while a receiver's move is on its way is taken once it is there. Dragging a
  lane's picture, or the wheel over it, scrolls the scale when it is zoomed in; a receiver moves
  by its handle. Under the scale a key names the dots: on the air (filled; lit while someone
  talks, grey while quiet), seen before (a ring), gone (a dashed ring). Tab goes through the finds
  in each lane and the dots on the scale, top to bottom, each read out as its label says it, and
  Enter (or Space) hears the one with the focus.
- **One lane per receiver** draws what it hears as a waterfall, newest on the right (the time
  scale above the lanes says so, "Time: newest on the right"), the last ten minutes kept (older
  time squeezed to the left), with the stations it writes. Each line is drawn at the frequencies
  it covers and at its own time, on one time axis that keeps moving, so nothing clears the
  waterfall: a window the receiver moves to shows at once what was seen there in those ten
  minutes, blank where nothing was, and a lane over a look's whole stretch shows all of it scaled
  to fit. The page keeps this only while it is open; a reload starts empty. A receiver that writes
  nothing is opened only while you look at it: nothing of it is written, and it is let go a few seconds after you stop looking or leave the tab.
- **A close-up** of a band opens when you choose one (its name on the scale, or a chip in the
  close-up's head), and round a station when you choose one in **Your stations** (its band, if a
  window holds it, else 300 kHz round it). Its receiver's lane takes the dial's height and shows
  only that part, fine enough to tell apart stations 5 kHz apart; the other lanes fold to one line
  each, and a click on one (or **Whole window**) opens the lanes again. A band two windows hold is
  shown by the receiver whose window holds more of it; one no window holds has no close-up. The
  fine picture starts when the close-up opens, drawn over the lane's coarser one, with a faint
  line where it starts; it is kept for at most ten minutes while the close-up is open, and let go
  when it closes. Its head names the receiver, the band and the part shown, with a chip for each
  band in the window ("in part" where the window holds only some of it). Its scale ticks every
  step of the band, by channel number where the band has channels, the step you hear lit, and
  the pointer and a click land on the nearest step. Past the window's edge nothing is drawn: the
  lane says "Outside A's window", with **Move A to take in all of** the band, and the edge is a
  line in the receiver's colour, with where it is. A band with nothing on the air says so
  ("Nothing on the air in Shortwave 49 m just now."), with when it is busy, as its guide says.
  A close-up the server refuses (nothing runs on the receiver, the part is outside its window, or
  that kind of radio isn't allowed yet) says why in the head instead, the lane keeps its coarser
  picture, and it is asked for again only now and then (every 10 s) until the server gives it: once
  something runs on the receiver, say, or the kind is allowed.
  While a close-up is open, + − and the wheel zoom it (from 10 kHz to the whole window) and 0
  shows the whole window; the wheel and a drag scroll it, stopping at the window's edges. The
  scale doesn't move meanwhile. Pointing at **Next signal**'s arrows in the listening bar (or
  focusing one) rings where it goes.
  On a phone, where Radio is a list, a receiver's row opens to the close-up of the band its
  window sits in (or its whole window): the same chips, then a strip with the newest fine row
  across the part, a mark for each signal and the steps under it, and the signals as rows in
  frequency order, each with the station's name where it is one of yours and what it does now.
  Seven show at first, with **Show more** for the rest. A tap on a row hears it; where hearing
  it asks first (its kind's confirmation, or no receiver free), the tap opens it as **Go to**
  does, with the confirmation left for you. The same **Move** shows where the band runs past
  the window; nothing else there moves a receiver.

  How it is worked out: a waterfall line's 1024 bins over a 2.4 MHz window are about 2.3 kHz each: too
  coarse to tell apart shortwave broadcasters 5 kHz apart. `GET /api/v1/receivers/<id>/closeup?lo=<MHz>&hi=<MHz>`
  looks closer at part of a running receiver's window, from the IQ it takes in anyway (a zoom FFT,
  `dsp/zoom.py`): the part's middle is mixed to 0 Hz and decimated, in the same frequency-translating
  FIR the narrowband channels use, to about 1.25 times its width; then Hann-windowed FFTs, half
  overlapping, are averaged over half a second, and the FFT bins inside the part are merged into
  at most 1024 (each the strongest). Over 300 kHz that is about 300 Hz a bin. The FIR's stopband
  starts where a signal would fold back into the part, so what folds lands outside it. Levels are
  against full scale, as the waterfall's, and the rows are in its form. The part is cut to the window,
  clear of its edges (60 kHz, where the dongle's own filter rolls off), and is at least 10 kHz wide.
  On a narrow part a bin is never finer than the spectrum resolves there (about 12 Hz at best), so
  fewer come than asked: 1024 over 15 kHz on a 2.4 MS/s receiver come as 819 of 18.3 Hz. It is
  worked out from the first ask until 3 s after the last, at most two parts a receiver at once;
  it never opens, moves or restarts a receiver (`closed` when nothing runs on it), and a narrower
  part takes a longer filter at a higher factor, so each part costs about the same: about 5 % of
  one core of an M1 Max (`closeup_timing` in the log, once a minute while asked, gives it in ms
  of CPU per second of IQ).
- **Marks** in a lane show where the receiver saw something: a broadcast station or digital
  block, a voice on a channel, or a carrier in an AM band, with **New** for a minute on a place
  never found before, whether a look around or a receiver found it: its name slides in and its
  dot pops onto the scale. A station that leaves
  the air stays as a faint *ghost*, "not seen since …" (it dims once as it becomes one), and its
  frequency can still be heard with **Hear it**; a
  channel that only talks now and then is *quiet now*. What each sweep or look just found is said
  under the receiver's lane for about seven seconds, and told to a screen reader: "New: a wide
  signal at 97.4", "Back on the air: Valley FM", "Not seen just now: Hill Country, looking again
  (1 of 3)", or "Checked: 5 still on the air"; walkie-talkies are only ever counted. While a look
  around runs, its line counts the same: "found 3 · still there 5 · not seen 1". A soft note goes
  with each line, only while the Radio screen is in front (never in a hidden window); the speaker
  button by the scale turns it off or on again, for this browser. With reduced motion nothing
  slides or pops; the line and the note stay. A receiver's Details in My setup has a quiet
  **Ignoring …** line that counts the steady carriers it sees and doesn't mark (constant tones
  that carry nothing); hover it for what they are.
  [What the receivers saw](#catching-radio-that-only-talks-now-and-then) has the rules.
- **What a receiver can do**: the small arrow after its chip in the receivers bar opens a short
  menu, as does a right-click (a two-finger click, Ctrl-click) on the chip or on the receiver's
  name in its lane, or Shift+F10 on the chip or its handle. What it does now comes first, marked
  **Now**: stay where it is and keep writing its stations, or what holds it (looking around,
  scanning, with the stretch and how much of it is swept, "88.00–100.00 MHz · 30% swept", and
  **Stop the scan**, or what keeps it from working). A receiver's own scan is drawn in its lane
  as a look's stretch is: the stretch it sweeps, what it found there so far, and its picture once
  swept, kept a few seconds after it ends. Then **Watch a band with C**
  ("Opens Amateurs 2 m; press Watch this band there to start it."), offered only on a band C's
  window holds where it is now; where there is none (in broadcast FM, say, where nobody talks
  now and then), pressing it says there is nothing to watch where C is now, and why. **Look around with C alone** sweeps
  the groups chosen for looking around with that receiver by itself, whatever its role, as a look
  around like any other (shown, followed and stopped the same way), and **Test its antenna**
  opens My setup at its details. Last, **Set aside…** lets another program use the receiver for a
  while: it asks first, saying what would stop there (its stations, a look around's stretch on it,
  what you hear on it, a scan, a check of its setup), and then the line beside the receivers says Wavescribe is letting
  go of it (a few seconds) and what it stopped. One that can't be done now says why when pressed.
  Nothing in it plays a sound or moves a receiver unless that is what the item you chose says.
  Choosing the receiver (its chip, or its handle on the scale) shows the same items in
  **Selected**, under what it does now, from the same list: there each is its name, with what it
  does on its hover.
- **A short menu on what you point at**: a right-click (a two-finger click, Ctrl-click) or
  Shift+F10 repeats the buttons in sight for it, with the same words, and nothing else. On a mark
  on the scale or the heading of what Selected shows: **Hear it** or **Stop**, **Add as a
  station…**, **Copy the frequency**, and **Forget it**
  last for a station gone from the air. On a band's name, on the scale or in Selected: **Watch
  this band with B** or **Stop watching**, and **Hear whoever talks** where it is offered. On a
  row of a band's list: its **Hear it** or **Stop** and **Add as a station…**, and Copy; on a
  channel someone talked on: **Skip** or **Don't skip**, and Copy. On an entry in Caught: **Hear
  it** where its sound is kept, **Read this moment** where its words are in Read, **Add as a
  station…**, **Add a name, tags or a note** (or Edit), and Copy. Something not shown yet is shown first, as a click would; what is greyed out or not
  there isn't offered; selected text and fields keep the system's menu.
- **A receiver set aside** for another program keeps its lane, dimmed, saying "Set aside:
  Wavescribe isn't using it." with the program that has it where the Mac says, and its chip says
  **set aside**, with nothing lit: it isn't a fault. Nothing is tuned, looked at or heard with it,
  and it stays set aside after a restart. **Use it again**, in its lane, its menu, its card under
  Selected or its row on a phone, takes it back: its stations come home to it.
- **A receiver that isn't plugged in** keeps its lane, dimmed, saying "Receiver B · not plugged
  in": nothing is tuned, looked at or heard there, and it comes back by itself once it is plugged
  in again. Its one action, in its lane and in its menu, is **Remove…**, which opens My setup at
  that receiver, where removing it says what happens to its stations before anything is done.
- **To move a receiver,** drag its handle on the scale, or focus the handle and press
  ↑ or ↓ (half a window), or Page Up and Page Down (band by band: to the middle of the next band
  above or below, digital ones included). It goes when you let go, or once the keys rest. Its
  window and its lane glide there in under half a second (at once where your Mac asks for reduced
  motion); one you drag follows the pointer. ⇧↑ and ⇧↓ there step what you hear by ten, and ⌥↑
  and ⌥↓ go to the next signal, as they do anywhere on the page while something plays; with
  nothing playing, it says so and names these keys. A receiver one of your stations is pinned to
  has a pin by its window on the scale; its tip, and the line beside it while it has the keys, say why it
  resists: a move that would stop that station asks first. The shortcuts list (`?`) names the
  map's keys under *Radio, on the map*: these, a digit for Go to, and + − 0 for the zoom (of the
  close-up, while one is open). With a
  receiver chosen (its chip or its handle), a click on the scale sends it there too.

  Moving a receiver this way is a **look**: it is lent there for as long as you look, by the same
  rules as a receiver lent to what you hear. One that would stop your stations, watches or alerts
  asks once, in the same panel ("Looking at … MHz with receiver A stops … while you look",
  **Look here** or **Not now**, and **Don't ask again**, which is Settings' same answer); one a look
  around holds asks there too: **Look when it's done** or **Stop the look around and look here**. A
  kind of radio's own question is asked only for hearing. While it looks, its lane says "Looking
  here for now · 3 stations paused", with **Keep it here** (a move of its own from then on, saying
  what that changed) and **Send it back**; it also goes back when you start listening on another
  receiver, and by itself a minute after its lane is no longer on screen. While it looks, your
  stations its window holds there are written; only the others pause. Listening inside its window
  keeps it lent; listening elsewhere on it lends it to what you hear instead. A receiver lent to
  what you hear says so on its handle's hover: **Keep receiver A here**, in Now playing, moves it.

  When **Keep it here** would leave out stations it writes, the page asks first: **Move anyway**
  or **Leave it**. Then one line says what changed: where it went, which of your
  stations each receiver writes now, which stopped (they stay your stations, and start again when a receiver
  hears them) and anything that didn't start, and why, with **Undo**; when another receiver could
  write what stopped, **Move B there** sends it.
- **Click anything** (a band, a signal, a station) and **Selected** says what it is and what is kept
  of that kind of radio (with nothing chosen, it says *Nothing selected.*); clicking moves no
  receiver, but for the scale while a receiver is chosen (a look, above). **Add as a station** makes it a station,
  written whenever a receiver covers it: by the receiver that covers it now, else a free one moves
  there. A receiver counts where it is now (lent to listen or to look elsewhere included), never
  where it is saved, here, on its chip and in its menu. Aircraft and ship radio, walkie-talkies, business radio and unlisted frequencies ask you
  first, once for each kind, if you haven't confirmed listening to it yet: a tick, right there and
  never ticked for you, with Wavescribe's own sentence and the kind's warning beside it (for
  walkie-talkies: fine for your own radios; other people's conversations are against the law in
  many countries), and where to take it back (Settings, Storage and privacy) ([What Wavescribe asks
  you](#what-wavescribe-asks-you-once-per-kind)). What may be done with each kind is the server's
  one table (`kind_rules`): the page holds no list of kinds of its own. Digital radio can't be
  added: in its place Selected says "Wavescribe doesn't decode digital radio: it shows that a
  signal is there.", with no button that does nothing. It can be heard, as noise: beside Hear it
  is "Digital radio: it will sound like noise; Wavescribe has no decoder for it." A digital find
  is listed, counted on its band, named and kept like any other find.
- **Hear it**, beside Add as a station, plays what you chose on the receiver that covers it, opening a free
  one if its window does; where none does, it borrows one that can tune there by the rules of
  [Point and hear](#the-radio-page), and asks first if that would stop anything. Digital radio
  plays as the noise it is, with its note beside the button. Once you have confirmed listening to walkie-talkies, Add
  as a station and Hear it are offered for them as for any kind, their words show live ("Shown
  live · nothing kept"), and once you confirm keeping their words and give them some days
  (Settings, Storage and privacy, *What's kept*), what was caught on them is listed in Caught. Nothing
  heard is kept or written. Where it hears only noise (no station on the frequency), the hiss
  plays 12 dB lower, never muted, and back at full level as soon as a station is heard.
  While it plays, **Details** under Hear it shows how strongly it comes in and sets the **Kind of
  signal** and the **Squelch** (**Automatic** opens it for a signal and keeps it quiet between
  them). Until you set the squelch there it is the band's own, and a squelch you set goes with
  each step of that listen in the same kind of signal. While the squelch keeps it quiet, the place
  under Hear it and the listening bar say so, with **Open the squelch**, which sets its lowest
  level; ← and → step the frequency selected by the **Step** chosen in the listening bar (Shift
  for ten steps), and what plays goes with it. ⌥← and ⌥→ jump to the next signal below or above that
  a receiver's window holds, of any kind, passing over steady carriers. For narrow FM and AM,
  **Advanced** sets the **Channel width** by hand (the band's usual width comes first); another
  frequency or kind of signal goes back to the usual width.
- **Selected** also takes a name, tags and a note for a frequency (**Add a name, tags or a
  note**), the same ones **Caught** shows (a tab of the panel, `#/radio/caught`: what the
  receivers wrote down without it being added as a station); the list on a phone offers them too,
  for a frequency of any kind: a name you give is always shown.
- **A link to a frequency** (`#/radio/at/145.5125/nfm`) opens Radio with that frequency selected
  and the focus on **Hear it**. Arriving never plays anything or moves a receiver. A link with a
  moment as well (`#/radio/at/145.5125/nfm/1800000000`, seconds since 1970), as **Show on the
  dial** in the menu of a line heard on the radio gives it in Read, also opens **Events** over the hour, day or week that holds it, with the
  moment marked "14:02, from Read"; one older than a week opens the frequency only. On a phone it
  opens the frequency only.
- **Hear whoever talks**, on a band you select whose channels talk now and then (walkie-talkies,
  aircraft, repeaters), plays whichever of its channels someone talks on. It stays on a channel
  while they talk and for 2 seconds after, then listens to them all again; its line says which
  channel plays ("someone talks on 446.03125, channel 3") or that it waits for someone to talk,
  and **Stay on channel 3** stops going round and keeps that one playing. It uses one receiver
  where it is now and never moves it: only the channels inside that receiver's window are heard,
  and those outside it, or right at its centre (where every receiver has a spike), are left out,
  and it says how many; so are its channels of digital radio, which would only sound like noise
  (Hear it plays one by itself). When none is inside, it says what the receiver covers, and **Move C
  there** moves one if you choose. Where listening to the band's kind isn't confirmed yet, the
  same tick as Hear it asks first, once for the kind. Each channel that talked is listed, *talking now* or how many times it talked;
  **Skip** leaves out a channel that is always busy (a data link, say) until **Don't skip**, and
  a channel where your receiver makes a signal of its own ([spurs](#finding-stations)) starts
  skipped. It stops with **Stop**, when you hear something else, when nothing has listened for 30
  seconds, when listening pauses, and when its receiver is unplugged or moves away (by your move,
  or sent to write your stations); after a move that keeps it playing, it says how many channels
  are now outside what the receiver hears. It never takes a receiver from one of your stations, it
  can't start on a receiver a look around has, and a look around never takes the receiver it is
  on. Meanwhile the receiver's lane says what it hears instead of *free*, and **Now playing**
  names the band and the channel. Nothing heard is kept or written.
- **Watch this band with C**, under it, starts a [watch](#catching-radio-that-only-talks-now-and-then)
  on the band. Before you press it, it says what is kept of that kind of radio by the settings in
  effect ([You decide what is kept](#you-decide-what-is-kept)): where its words are never kept
  (walkie-talkies, by default), it is shown live in Read while it runs and nothing is written
  down, not even when a channel was busy; else how long its words, and its sound where that is
  kept, stay on this Mac. **Read** shows what it writes and **Stop watching** ends it.
- **Go to**, at the head of the scale (in the list's head on a phone), shows any frequency you
  type, as a click there would: `101.5`, `101,5`, `101.5 MHz`, `446.00625`, `145500 kHz` or
  `1.09 GHz`. A number without a unit is MHz. It says plainly when what you typed isn't a frequency
  or is past what your receivers reach (and what to type when you probably meant kHz). It never
  moves a receiver or plays anything: **Selected** offers Hear it and Add as a station as for a click. A digit
  1 to 9 typed anywhere on the page (but a field, a dialog or a menu) starts a number there; 0
  shows the whole scale. On a phone it adds an *At …* section to the top of the list, saying what
  is there.
- **Now playing**, at the foot of every page while something plays, names it and its frequency,
  with Stop, mute and volume. For a frequency heard live it is the tuner: the frequency is large,
  its unit right after it (kHz on medium wave and shortwave, else MHz), underlined as a field you
  can type over (a box on hover; Enter goes there, by the same rules as a click). Under it are the
  band and the channel heard where the band lists channels ("Walkie-talkies · channel 3"), or "Not
  in a band" and how it is heard ("narrow FM"). What you hear is marked by an arrow on the scale
  and, with its frequency, on the left of its receiver's lane, clear of the finds' names. Beside
  the frequency are two pairs of arrows. ▼ and ▲ round the step step by it; the step between them
  is its menu (**12.5 kHz steps**, **Channel by channel**…, the band's own first, marked "the
  band's own"). Held down, they step once, again after half a second, then three times a second. ↓
  and ↑ do the same wherever a control doesn't use them, Shift for ten. The double arrows round
  **Next signal**, or ⌥↓ and ⌥↑, go to the next signal below or above that a receiver's window
  holds, from any page, one at a time. Pointed at or focused, each arrow says where it goes and
  its key ("Next signal up: 6040 kHz (⌥↑)"); at an end it is dimmed but still focusable and says
  why ("No signal further up in the receivers' windows."). The keys are named beside the pairs
  until you first use one. On a phone the pairs take a row of their own, under what plays. The bar
  names the receiver, and a receiver lent to it with **Keep receiver A here** and **Send it back**
  (the lent receiver's lane is drawn where it is for now); Escape (where nothing else takes it,
  and before it goes back a page) or ⌘. stops it. **Add as a station…** makes it a station. Why a
  click couldn't play is said there for a while, even when nothing plays. A recording played over
  a station you hear live pauses it, and **Back to live** gives it back; when what you hear stops
  by itself (its receiver moved, was unplugged or taken, or nobody listened for 30 seconds), the
  bar says why, with **Hear again**.
- **Your stations** lists the stations added from radio, each with the receiver writing it now or why it
  waits: switched off, waiting for your confirmation, no receiver covers it, its receiver is
  unplugged or used by another program, or waiting its turn.
- **Found**, the tab after Caught ([Found](#found)), lists every place found and every place you
  saved, newest first: its frequency, what was learnt about it ("speech, sounds like French") or
  its name, its band and its state ("on the air", "quiet", "not seen since 14:02", "saved by
  you"). **All bands** narrows it to one band. A click on a row shows it on the scale and under
  Selected; Enter or a double-click hears it, by the same rules as a click on the scale. Tick
  rows for **Add as stations** (the sheet of stations you can add opens with them ticked, except
  one whose kind waits for your confirmation or that can't be added), **Check again** (a look at
  those places only) or **Forget**. A kind of radio that asks first gets no New there.
- **Save**, in the listening bar and under Selected for a frequency that isn't a station, keeps
  the place in Found to look at later, with a name if you type one; nothing listens to it.
- **Add a receiver**, after the last receiver in the receivers bar, shows the USB receivers the
  Mac sees that Wavescribe isn't using yet, each with **Use it**, and looks again by itself every
  few seconds while it is open (or press **Look again**); where it finds none it says why, as My
  setup does, of what the Mac sees beyond the receivers in use. **Add a receiver by its serial
  number** is there too. The narrow list's **Add a receiver** opens the same.
- **My setup**, at the right of the receivers bar, lists each receiver's tuner and antenna and
  how likely each band is with it ([Tuners and antennas](#tuners-and-antennas)). It is a button while it
  has something to ask (a receiver not plugged in, or one with no antenna chosen), and says which.
- **In a narrow window, or on another device,** the page is a list: each receiver's state, your
  stations, the watches running (under *Watching*, with **Read** and **Stop watching**) and what
  was heard lately. Only the Mac itself can move a receiver or add a station, and the map, Hear
  whoever talks and Watch a band need a wider window: the list's head says what only the Mac can do, and its last line
  what needs a wider window.

Radio's views each have a note ([Notes on each screen](GETTING_STARTED.md#help-and-about)). *The
radio around you* and *Tuning by hand* open only when you ask (**About this screen**, the
header's ?, or **Show its note** in Help), at the top of the panel beside the map, or under the
heading in the narrow list. Caught and Events show theirs (*Caught on the air*, *What happened*) above the
list of what was caught, *Look around* stands under *Where shall I look?*, and *Stations you can
add* under the plan's heading.
*Choosing an antenna* is in My setup, above *Your antennas*, while a receiver has no antenna
chosen.

### Looking around

**Look around** sweeps every band you choose to look in, in one go, with every receiver that is
free. The first time, it asks where to look (*Where shall I look?*, with how long it will take
and which receivers it will use); after that, **Look around for me** looks where you chose last,
as the line under it says ("Looking in: Radio stations, Amateur radio · change", and its tip
says how long and with which receivers), and **change** opens the same page with your choice,
where nothing is looked at until you press Look around for me. The groups are looked in, and
named, in the order you ticked them: a group ticked again goes last. While a look runs, its line
says where it looks. The groups: the bands of your region that a receiver tunes, in a few plain
groups (Radio stations, Aircraft, Ships, Amateur radio, Weather, Walkie-talkies and
business radio, Everything else). A group your region has no band of isn't offered. The groups
of radio meant for everyone start ticked: Radio stations, Amateur radio and, in region 2 (the
Americas), Weather. Ticking any other group asks
nothing: a sweep finds where signals are (their frequency, width and strength), never what they
carry. Hearing what it found asks then, once for each kind of radio that isn't meant for the
public ([What Wavescribe asks you](#what-wavescribe-asks-you-once-per-kind)). You can change the
groups at any time.

Each stretch's picture shows as soon as it is swept, before the next one starts and before FM
stations' names are read. After that quick pass, a look can walk (the API's and `radio look`'s
`walk`): each receiver it uses goes window by window over what was swept, so its waterfall moves
along and what it does on any free receiver happens at each place: it settles and looks (what a
place held before and doesn't now is told by those looks), and a find may be listened to for
speech or music, by the same rules as ever. A stretch of up to 16 windows (about 36 MHz) is
walked whole; in a longer one, only the windows the quick pass found something in. A window
takes about 2 seconds once looked at, longer while a find there is being listened to, 20 seconds
at most; how long the walk will take is said as it begins. Places already found can be checked
again the same way, with no sweep (the API's `places`): only the windows that hold them are
walked, and each place is answered seen there or not, with how far its ladder has got. Looking
and the picture never ask anything.

A look around sweeps each chosen band once with `rtl_power`, at the resolution a scan of that
band uses, and names FM stations from their RDS, as a scan does. Bands that touch or overlap are
swept together, never across a gap. Nothing outside your choice is swept, not even a band inside
one you chose: with Amateur radio chosen and not Everything else, the 70 cm band is swept
around the 433 MHz devices inside it. Only what is found inside the chosen bands is kept; a find
of private radio stays in memory only unless you keep private radio ([What is found of private
radio](#what-is-found-of-private-radio)). What is found goes to the heard list, as a scan's does, and shows as marks on the receivers' scale
([What the receivers saw](#catching-radio-that-only-talks-now-and-then)). A find outside every
receiver's window is a mark at rest that no receiver holds (`held_by` is empty): **Hear it**
then offers to move a receiver there, as for any such mark. The result says which groups weren't
looked at.

A look around takes every receiver that is free when it starts (only those set to look
around, when one of them is free: [What each receiver is for](#what-each-receiver-is-for)): one that writes no station, isn't
covering for another, isn't tuned by hand, playing on **Now playing** or testing its antenna, and
isn't used by a scan or another program; and only while listening isn't paused. It never takes one
of the others. Each receiver takes the next stretch left that its tuner reaches, sweeps it, names
the FM stations in it, then takes the next. The stretches come in the order you chose the groups
in (radio stations first when you chose none), so what you chose first is found first; with more
than one receiver, that order is kept only where it makes the whole look no longer, and otherwise
each takes the longest stretch left, so the receivers end at about the same time. The plan's words
("Look around: Amateur radio, Radio stations") follow the same order. A
receiver's first sweep says which tuner it has, if nothing had opened its dongle before: a
stretch it took then and turns out not to tune (CB radio, on an E4000) goes back to the others,
nothing of that sweep kept, and is never given to it again; one no receiver here tunes is left
out and said. A receiver
with no stretch left that its tuner reaches is let go at once, while the others sweep on: its
stations and its waterfall come back then, not when the whole look ends. What each stretch finds
shows as soon as that stretch is done.

On the Radio page, a receiver the look holds is drawn on the stretch it sweeps: its window, outlined,
glides there on the scale (it jumps where the system asks for reduced motion), and its lane says
which ("sweeping 430–433 MHz · 2 of 5", then "naming the stations in …" while it reads their
names). A sweep takes in no picture, so while a receiver sweeps its lane shows what was seen in
the stretch before and is labelled *nothing new until swept*, then *strongest while swept* once
each stretch's spectrum is in, as soon as that stretch is swept (Details folds it out under the
stretch at once too); the spectrum also joins the waterfall, over the time the sweep took. While
it names the FM stations it found, it does hear them, and the lane shows that picture: the part it
listens to now, drawn in its place in the stretch between two thin lines in the receiver's colour,
a new part for each group of stations named together. The lane writes the finds as they come,
**New**, for a minute, where this look first finds something (walkie-talkies only *seen* until you confirm listening
to them; digital finds like any other). When a stretch is done its lane shows the
stretch's spectrum, the strongest level each frequency reached, for a few seconds, said to be done,
before it follows the receiver to its next stretch; meanwhile its window on the scale is no longer
drawn as the one being swept, and the line above the map names it as done ("Looking around with C.
B is done with its stretch."), so every receiver the scale shows in the look is named. This only
shows: nothing on the page moves a receiver during a look.

After that quick pass, every look the page starts walks what it swept: each receiver it uses goes
window by window, its window gliding along the scale, and its lane shows its own live waterfall
there, "looking around · window 3 of 10". Each find at that window carries four small dots, one
for each rung of how far it is identified (where, shape, sound, what it is), the next one pulsing
while it is listened to; the line above the map says what is left of the walk, or how long it will
take as it begins. **Look around with A alone**, in a receiver's menu, is the same look given only
that receiver.

The look runs in Wavescribe, not in the page:
closing the page doesn't stop it; **Stop** does, and so do pausing listening and stopping
Wavescribe. While it runs, its receivers are its own: no scan, move or tuning by hand on them.

FM radio is always on the air, so a receiver that sweeps it and hears nothing tells you about
the receiver, its antenna most likely, not about FM. Hearing means finding at least 3 FM
stations, each at least 8 dB over the noise around it (what a scan counts as a signal), or
reading the names of at least 2 different stations: one or two strong local stations come
through even with no antenna, and one of them may even send its name through. When a receiver
doesn't hear FM, what it found is put aside and FM goes to a receiver that hasn't tried it, one
the look has or one free now, and never back to that one. Once one hears it, or no receiver is
left to try, the look names a receiver only if it found no station at all there, or another
found clearly more: heard FM where it didn't, or found at least 3 stations more. A named
receiver's sweep isn't kept (it would mark the stations you heard before as gone). What the
others found is kept: the best sweep, with any station the rest found besides, each counted
once, as the stretch's last run, under the receiver of the best sweep. So when every receiver
that tried found the same few stations, or a receiver alone found one or two, nobody is named
and nothing is said: that's the place, not the antennas. When the look names one, it says so
when it ends, and names a receiver that looked there after it and heard FM or found clearly
more: "Receiver B heard nothing on FM radio, where stations are always on: check its antenna.
Receiver A looked there instead." (without the second sentence when none did). When every
receiver here that reaches FM radio found nothing there, it says only that: "No receiver heard anything on FM
radio, where stations are always on: check the antennas." (with one receiver, "Receiver B heard
nothing on FM radio, where stations are always on: check its antenna."). Hearing nothing in
another band is no sign of anything: amateur radio is often quiet. On the Radio screen that
sentence follows the look's line, with **Open My setup**, where the antenna is checked, in place
of the page's own advice. Under **Details**, a stretch shows only as it ended, not each receiver's try.

Your stations always come first. When a receiver writing your stations stops (unplugged, say)
and no free receiver can cover for it, or one of your stations waits for a receiver the look has, the
look gives one of its receivers up at once (one that can cover, else any) and the stretch it was
sweeping goes back to the others. The look goes on with the receivers it has left, or waits for
one to come free, and says so: "Receiver B stopped looking around to write Valley and Hill: your
stations come first. The look goes on with receiver C." It doesn't take back a receiver it gave
up while the stations it gave it up for still wait.

A look never waits for ever, since only one look runs at a time. Once it has waited 10 minutes
with nothing swept (counted from the last stretch it swept, not from its start), it stops
waiting and ends. The groups it swept nothing of count as not looked at, and it says so:
"Stopped waiting: no receiver came free. Not looked at: FM broadcast, Amateur 2 m." What it
found before is kept.

A receiver that can't sweep (not plugged in, pulled out as it sweeps, opened by another
program, or failing) isn't taken again in that look: the stretch it was sweeping goes back to
the others, and the look says which and what to do, first: "Receiver B isn't plugged in: plug
it in, then look around again. The look goes on with receiver C." When only receivers that
couldn't sweep reach what is left, it doesn't wait: it ends at once, with what is left not
looked at. Plugged in again, the next look uses it. A receiver counts as pulled out when the
radio tool says no dongle has its serial, or when it stops giving anything and the USB registry
says none has it.

Before it starts, the page can say how long it will take: each stretch's sweep (`rtl_power` opens
the dongle in about half a second, then a hop takes about 40 ms, with at least 2 seconds of
averaging per sweep and, at fine resolution, a second sweep of a second to fill in the hops'
centres), shared between the free receivers as the look shares them, plus about 12.5 seconds per 2
MHz of FM band holding stations, to read their names (from 4.5 seconds when every name there is read
at once to 12.5 when a station sends none or is too weak to read, as one nearly always does on the
air). The stations counted are those the heard list has. How
many FM stations there are to name isn't known before a first look or scan has found them, so until
then naming is counted as if every 2 MHz of the FM band held stations, the most it can take, and
the page says "up to about". In Europe the first look around (FM, 2 m and 70 cm) takes about 16
seconds of sweeping with one receiver and 8 with two, plus the names: at most about 2½ minutes.

From a program: `POST /api/v1/radio/look_around` with `groups` (ids from `groups` in
`GET /api/v1/radio`) keeps the choice in `config/ui.toml` (`[radio.look_around] groups`)
and answers with the radio view. It asks no confirmation, whatever the groups hold. A choice is
refused, never narrowed:

- `not_offered` (409, with `groups`): your region has no band of that group a receiver tunes.
  `unknown_group` (409, with `groups`): no such group. A `groups` that isn't a list of ids, or
  is an empty one, is a 400 `bad_request`.

`GET /api/v1/radio` gives `look_around`: `groups` (the choice; null until one is made),
`default` (the groups a first look around covers), `looked` and `not_looked` (group ids; `groups`
beside it has their names), `confirmed` (always empty, for pages made for an earlier version),
and `refused`: null, or the refusal above when the region has changed since the choice was made. `POST /api/v1/radio/scan` with `band: "look_around"`
looks around with the choice, or the default while there is none. A choice the region no longer
allows is refused before anything is swept, with the same codes. That look uses the one receiver
named in `device`, as a scan does; while it runs, `done` and `total` count the hops of all its
sweeps and `note` says which band it is on ("2 of 4: Amateur 2 m"); the job's `look_around` has
`looked`, `not_looked` and `runs`, the stretches it sweeps (`lo_mhz`, `hi_mhz`, `bands`). When it is
done, `signals` holds what it found, `spectra` each stretch's spectrum, and `spectrum` is null. Each
stretch is saved as a scan of its own.

`POST /api/v1/radio/look` looks around with every free receiver: `groups` (optional) is
chosen first, as `/look_around` chooses it and refused alike, `rds` (default true) names FM
stations, `walk` (default false) walks the receivers over what was swept afterwards,
`receivers` (optional) looks with only those, whatever their role, and `places` (each `mhz`,
and `width_khz` if known) checks those places again with no sweep, each answered in the
look's `walk.places`. `GET /api/v1/radio/look` gives `{"look": …}` (null before the first)
and `DELETE /api/v1/radio/look` stops all of it. It is refused (409) while listening is
paused (`paused`), while another look runs (`looking`), when no receiver is free
(`no_receiver`, or `set_aside` when some are set aside for another program), when
`receivers` names none or one that isn't there (`bad_receiver`), when `places` isn't a list
of places (`bad_places`), when no receiver tunes any band of the choice (`out_of_band`) and
until the terms of use are accepted (`terms`); a place of a kind of radio the token isn't
given is 403 `not_given`. The look:

- `phase`: `starting`, `looking`, `walking` (after the quick pass, while the walk runs),
  `waiting` (no receiver to sweep with now; for 10 minutes at most with nothing swept, then
  `done`), `done`, or
  `error` with `error` (`cancelled` once stopped); `what` ("Look around: Radio stations,
  Amateur radio"), `looked` and `not_looked` (group ids), `started`, `seconds` so far;
- `estimate_s`: how long it was to take, as said before it started, or null, and `estimate_kind`:
  `about`, `at_most` when FM was to be named and none of it was heard yet (naming counted as if
  every 2 MHz of the FM band held stations), null with `estimate_s`;
- `left_s`: about how long is left now, as the look learns it: each stretch's sweep by how far it
  has got, and naming by the listens left once a sweep has counted them (12.5 s each), shared out
  over the receivers it holds; null while it holds none. `left_kind`: `at_most` while a stretch
  whose FM stations no one has counted yet is still to be named, else `about`. The page says
  what is left from this, and says when a receiver is naming the stations it found;
- `swept`: how much of it is swept, from 0 to 1 (hops); `runs_done` of `runs_total` stretches;
- `runs`: every stretch, lowest first: `lo_mhz`, `hi_mhz`, `bands`, `state` (`waiting`,
  `sweeping`, `naming`, `done`, `left_out`: no receiver here tunes it (as their tuners are
  known, at the start or once a sweep has said one), counted in neither
  total, `unswept`: it stopped waiting before a receiver came free for it, or `handed_on`: one receiver's try
  of FM radio there that isn't the one kept, when more than one receiver swept it (a receiver
  that didn't hear FM hands it on to the next), counted in neither total; the stretch's `done`
  run comes after its `handed_on` ones, under the receiver whose sweep is kept), `receiver` (the
  one sweeping it or that swept it, else null), `naming` (`done` and `total` naming listens,
  while it is `naming`, else null) and `heard_nothing` (true when its receiver is
  named for hearing nothing on FM radio there: on a `handed_on` run, or on the `done` one when
  every receiver that tried is named);
- `heard_nothing`: the ids of the receivers named for hearing nothing on FM radio in this look,
  sorted; empty when none is. The note then says to check their antennas;
- `receivers`: every receiver the look holds now, and only those (the same ones the radio view
  lists with `looking: true`), each with `id`, the stretch it sweeps (`lo_mhz`, `hi_mhz`, `bands`)
  and `phase`: `sweep`, `rds` while it reads FM names, or `letting_go` once it is stopped (given
  up, or the look stopped) until `rtl_power` has let the dongle go, with `lo_mhz` and `hi_mhz`
  null and `bands` empty. A receiver with nothing left in its reach is let go at once and leaves
  the list;
- `found`: how many finds so far in each group looked at, by group id (0 where none yet);
  `signals`: every find so far, as a scan's, each with `short` (the few words a label shows
  after its frequency, as a mark's [ladder](#how-far-a-find-is-identified) gives them; null for a
  kind of radio not confirmed, which is counted, not named); `spectra`: each stretch's spectrum once it is
  done, else null, in the order of `runs`;
- `gave_up`: each receiver given up for your stations: `receiver`, `for` (the stations' ids),
  `at` (seconds since 1970); `chosen`: the receivers the request named, sorted, or null;
  `fallback`: a sentence when no receiver set to look around was free and it looks with
  others, else null; `walk`: null unless it walks, else `windows_done` of `windows_total`,
  `expected_s`, `left_s`, `at` (each receiver walking now: `receiver`, `center_mhz`,
  `span_mhz`, `since` and its `finds`) and, with `places`, `places` (each `mhz`, `seen`,
  `rung` and `waits`); `failed`: each receiver that couldn't sweep in this look,
  `receiver`, `code` (`unplugged`, `busy`: another program has it, or `failed`) and `said` (the
  sentence, with what to do); and `note`, a sentence while it waits, once it stopped waiting,
  gave a receiver up, had a receiver fail or hear nothing on FM radio, or when a stretch was
  left out, else empty.

The radio view's `look_around` also gives `free` (the receivers a look would take now, empty
when none is), `set_aside` (those it skips, set aside for another program) and `estimate_s`
with `estimate_kind`, as the look's (both null when no receiver is free or the choice can't be
used now). Each
of its `groups` has `open` (always true) and `asks_first` (always false): choosing where to look
asks nothing; both are kept for pages made for an earlier version. A receiver a look has is
listed with `looking: true` and `busy_code` `scan`; a scan on it is refused (`looking`), so are
tuning it by hand (`looking`) and moving it (`held`). Where to look is asked once: `ask` is true
until a choice is kept (`groups` not null), and `looking_in` says where a look looks now, in
words ("Looking in: Radio stations and Amateur radio"), for a page that shows it under the
button with **change** instead of asking every time. The choice is kept in `config/ui.toml`
(`[radio.look_around] groups`) and changed with `POST /api/v1/radio/look_around`, as above.

### Stations you can add from here

Once a look around has found something, Wavescribe can say what your receivers can reach and
how, and add it in one step. It answers from the last look's finds, or from everything heard
(**all**), so you can ask again later.

What was found is grouped as the look's groups are (Radio stations, Amateur radio…), with how
many are talk and how many mostly music where a station says so in its RDS programme type. A
type that means one thing in Europe's table and another in North America's counts as neither in
ITU region 2. Kinds of radio that ask first (aircraft, ships, walkie-talkies) are only counted,
nothing of them named, until you confirm listening to that kind. Then aircraft and ship radio is
proposed like any other, and walkie-talkies and other private radio are listed but never ticked
for you. Digital radio is left out of the plan: nothing decodes it, so there is nothing to add.
The page holds the same whatever a plan says: a find of a kind that waits on a confirmation is
never ticked for you, and one whose adding a fact rules out never has a tick (it would stand under
*Not with this setup* with the kind's fact). The sheet's first line is the server's own
(`found.words`), saying where the list comes from.

The proposal follows one rule: talk first, then stations that don't say what they send, then
music, the strongest first; as many as your free receivers can hold. A receiver writes several
stations only inside its window (about 2.2 MHz), so each receiver's place is chosen to hold as
many as it can, the receiver whose antenna suits them first. A receiver that writes your
stations never moves: a find inside its window is written there too, and the plan says so. The
plan never proposes a find heard less than 10 dB over its noise, or the same programme heard
more strongly on another frequency.

In a shortwave broadcast band, taken in through an upconverter, a find is a signal, not a
station, until it is listened to (CB, the amateur bands, and 11 m's broadcast band on a receiver
without an upconverter are offered as anywhere else): a carrier there
looks the same whether it carries speech or nothing. It is listed with "A signal
at 6035 kHz. Listen to find out whether it carries speech." (`listen_first` and `note` on its
row) and never proposed; hear it, and add it if it talks. Signals with something seen beside
their carrier come first in the list, as likelier to carry sound; that says nothing more.
Scans list nothing found on medium wave yet
([Medium wave and shortwave](#medium-wave-and-shortwave)).

Each part of the answer says itself in a sentence: "Receiver B moves to 98.4 MHz to write
Valley FM and Harbour Talk." What isn't proposed says why:

- **You can, but choose**: it fits too, or it fits *instead of* the finds of one receiver's
  window ("Instead of Valley FM: too far apart on the dial for one receiver").
- **Not with this setup**, with one reason and what would change it: another receiver is
  needed, no receiver here tunes it, it is too weak to write reliably (a better antenna, or the
  same one higher up or outdoors, may bring it in), this Mac writes no more at once, or it is the
  same programme as another find.

It also says what else your receivers could carry ("One more receiver would also reach Hill
News"), and what this Mac can: how many stations it writes and translates at once, as measured
on the same kind of Mac (the same chip, at least as much memory). Where that wasn't measured,
it caps nothing and says nothing of it. With nothing found at all it says so in one line, with
the way forward: "Nothing found yet: a look around finds what's on the air near you." (after a
look around: "Nothing found in the last look around."). The page then shows that line and
**Look around for me** alone: nothing to tick, and no Start. When the list isn't the last look
around's, its first words say so: "No look around has run since Wavescribe started, so this is
everything heard so far.", or, asked for everything heard, "This is everything heard so far,
not only the last look around."

Adding the choice moves each window's receiver (a move you can undo, as any move) and adds
each find as a station on any receiver, in the language you give for it or, by default,
detected. It is the same as Add as a station, one find at a time: a kind of radio that asks first is
added only once listening to it is confirmed, never by itself, a digital find is refused with the
fact (code `fact`), and its own refusals apply. The
answer says what started, what waits and what wasn't added, and why.

On the Radio page, once a look has found something, its line ends with **Stations you can add
from here**, which opens the plan in place of the dial (of the list on a phone); a look never
opens it by itself. It says first what the plan adds and what was found (ending with what it
doesn't list: finds of a kind whose listening isn't confirmed, and where that is asked, and
digital signals the scale shows, which nothing decodes), then shows a little
map: the dial's scale, a dot for each find ticked (a ring where it has no receiver) and each
receiver's letter where the plan puts it (outlined where it doesn't move), with
each receiver's part under it in the plan's words, and the receivers it leaves free, quietly,
as the plan says them ("C free"). Unticking everything asks for the plan of nothing chosen
(`finds=none`). The rows below come as the plan first sorts
them, and stay where they are while you tick:

- **You can add these now**: the proposal, ticked; and private radio's finds that fit too
  (once you confirm listening to it), never ticked for you, each with what is kept of that
  kind. A kind that asks first and isn't confirmed yet is only counted, with what it waits
  for; digital radio is never offered, since nothing decodes it.
- **You can, but choose**: the rest of what fits, or fits instead of something, saying which.
- **Not with this setup**: no tick; each says why and what would change it.
- **Signals to hear first**: medium-wave and shortwave broadcast finds nobody has listened to
  yet; no tick, each with its "A signal at … kHz" sentence. Hear one on Radio, and add it there
  if it talks.

Each row says what it is (its programme type, else talk or music) and how strongly it comes in.
A tick asks Wavescribe for the plan of that choice: the map, the receiver beside each ticked
row, a ticked row's trouble ("No receiver left: …") and the count on **Start with these**
follow its answer; nothing moves meanwhile. Under the rows: the kinds only counted ("Aircraft:
2 finds not shown: listening to aircraft and ship radio asks you first."), each with that kind's tick, Wavescribe's own
sentence for listening to it: ticking it confirms it there and then, and the plan is asked for
again with those finds named. Should listening to a kind be taken back after the plan was asked
for, ticking one of its finds adds that kind's tick, which Start points at until you give it.
Then what one more receiver and this Mac could carry, and "Not looked at: … · change".
**Start with these** adds the choice; when all of it started, the page goes back to the dial, where the receivers glide to their places, and says
what started; otherwise it says what waits and what wasn't added, and why. If the receivers
changed since the plan was made, it shows the plan as it stands now and says so.

From a terminal: `uv run wavescribe radio plan` shows it; `--all` takes everything heard;
`--finds ID,ID` shows the plan for those finds instead (`none`: nothing chosen), changing
nothing; `--add ID,ID` adds those finds as stations (`--language ID=fr-FR`, `--acknowledge utility`);
`--json` gives the server's answer as one line
([COMMANDS.md](COMMANDS.md#wavescribe-radio-plan)).

From a program: `GET /api/v1/radio/plan` (`all=1`; `finds=ID,ID` asks the plan for that
choice instead of the proposal, changing nothing; `finds=none` for nothing chosen, which `finds=,`
also says). The answer:

- `from`: `look` or `heard`; `look`: the look it answers from (`started`, `phase`, `looked`,
  `not_looked`), or null;
- `found`: `finds` (each with `id`, its frequency in Hz as text, `freq_hz`, `mhz`, `band`,
  `group`, `class`, `mode`, `name`, `kind` (`talk`, `music` or null), `pty_name`, `snr_db`,
  `strength` (`strong`, `fair`, `weak`), `same_as`, `asks_first`, `kept`: the one of your
  stations it is already, or null, and `short`, as a mark's ladder gives it), `groups` (`group`, `name`, `count`, `talk`, `music`, `words`),
  `asks_first` (the kinds not confirmed yet, each `group`, `name`, `class`, `count`, `after`:
  the confirmation they wait for, and `words`), `seen_only` (finds of a kind no station can
  be made of, digital radio: each `class`, `count` and `fact`, counted, never listed), and
  `words`;
- `plan`: `id` (send it back to add it only as it stands), `rule`, `words`, `start` (the
  button: "Start with these (3)"), `now` (the finds written with it, in the order chosen),
  `windows` (each `receiver`, `centre_mhz`, `moves`, `finds`, `antenna` (`no_antenna`,
  `antenna_unsuited` or null), `better`, `weak`, `outshone`, `words` and `note`), `choose` (each
  `find`, `instead_of`: the finds it would replace, none when it fits too, `ticked` (false)
  and `words`), `not`
  (each `find`, `reason` (`needs_receiver`, `out_of_reach`, `weak`, `mac_limit`,
  `same_programme`, `heard_nothing`), `words`, `fix`, and `ticked` when you had chosen it), and
  `more` (the windows more receivers like these would add, the first the one more receiver
  would reach). A receiver the look around named for hearing nothing on FM is never given
  finds there (nor within half a window of it): where that leaves a find with no receiver, its
  reason is `heard_nothing` ("C heard nothing here in the look around: check its antenna.");
- `capacity`: `receivers` (`free`: how many receivers are free to move; `used`: how many the
  plan gives finds to, moving or not; `left_free`: how many it leaves free; `left_free_receivers`: those,
  each `receiver` and `name` ("C"); `left_free_words`: "C free", or null when none is;
  `heard_nothing`: the free receivers that heard nothing in the look around, each `receiver` and
  `name`, counted neither used nor left free, and named in `words`; `short_by`; `words`) and `mac` (`write_max`, `translate_max`: more
  didn't keep up, so the plan adds no more than that; or `write_at_least`, `translate_at_least`:
  every step tried kept up and more weren't tried, so it caps nothing; `measured`, `models`,
  `how`, `writing`, `translating`, `room`, `words`: "This Mac writes at least 14 stations at
  once and translates up to 3 of them, as measured on this kind of Mac; 2 write now.", null
  until this kind of Mac is measured);
- `words`: what the page says first.

`POST /api/v1/radio/plan` with `finds` (ids), `languages` (id → BCP-47) and `plan` (the id GET
gave) adds them.
A find `languages` doesn't name is given the language you said is on the air at the first run;
several are told apart among them, and with none named ("I don't know yet") it is told apart by
itself. It plans again from what is here now and answers `started` and `waiting` (each `find`,
`station`, `name`, `receiver`, `state`, `reason`, `station_reason` and `words`), `moved` (`receiver`,
`from_mhz`, `to_mhz`, `words`), `refused` (each `find`, `name`, `code`, `error`: `acknowledge`,
with `says` and `confirm`, the call that confirms the kind, `POST
/api/v1/radio/confirmations/{kind}/listen`, an admin token's own; `kept`, a reason of `not`, or
Add as a station's own) and `words`. Refused as a whole (409): `paused`, `looking` (a look around
runs), `no_finds`, `bad_finds`, `unknown_find` (not heard here, with `finds`), `bad_languages`,
and `changed` (with `plan`: the plan as it stands now, when the receivers changed since the plan
you send was made). A started station's `state` is
`running`, or `starting`: made and given a receiver, and not running yet, which takes a moment and
is never a sign it is stuck. A waiting one's `reason` is the receivers' code, or `not_started` with
what starting it said. `station_reason` is the station's own line, as the stations list says it
(it plays without text until a speech model that tells languages apart is there, say), whatever
its state.

## Listening by hand

On Radio, **Hear it** plays any frequency a receiver covers, like a hand-held scanner: nothing is
written down, stored or checked for alerts. Select a frequency (click it in a lane, a mark, a
row of a band's *What's here*, or type it in **Go to**) and press **Hear it**; a click inside a
lane hears that point at once. It plays on the receiver whose window holds the frequency.
Where none does, it borrows one that can tune there: the receiver goes there for as long as you
listen, its saved place untouched, and goes back by itself when you stop. Hear it pressed again
while it starts, or on what already plays, asks once: what plays goes on as it is, and a
borrowed receiver doesn't start again.

- A receiver that writes nothing just goes.
- One that would stop something (stations written or listened to, a watch, the alerts on them) asks
  first, naming what would stop: **Listen here** (**Look here** for a look) goes ahead, and what it
  stopped starts again when you stop listening, however that happens (you stop, you listen
  elsewhere, the page closes, the receiver is unplugged, listening is paused: then on resume). You
  can choose to be asked never again (**Don't ask again: always do this**), and change that back:
  the setting is `radio.ear.take`.
- A receiver that is looking around or scanning is never taken unasked: Hear it says how long
  the look has left; **Listen when it's done** waits for it, and **Stop looking and listen now**
  (**Stop the scan and listen now**) ends it first.
- **Keep receiver A here**, in Now playing (**Keep it here** on a look's lane), makes the receiver
  stay where it went, as a move of yours: what that place hears starts again, and what it doesn't is
  said once and waits for a receiver that hears it. **Send it back** is Stop.
- While it is lent, moving that receiver waits for Hear it to end, or for Keep receiver A here, and
  so does changing its centre under its Details (code `held`). Meanwhile it writes your stations
  that its window holds where it is now; only the others pause, and they start again when it goes
  back. Adding or starting a station it hears there keeps it there, as Keep receiver A here does;
  starting one only its saved place hears sends it back first.
- Moving a receiver on the Radio map (its handle, its keys or the scale), to see any place
  its tuner reaches (with one receiver
  and one antenna, say), lends it there the same way: its saved place untouched, the same one
  question if that would stop anything (answered once for both by **Don't ask again**), and **Send
  it back** or **Keep it here**. It also goes back by itself when you start listening on another
  receiver, a minute after nobody looks at its waterfall, when it is unplugged, or when a scan
  or the hand tuner takes it; on a pause, what it paused waits for resume. Hear it inside what it
  shows plays on it; Hear it elsewhere on the same receiver carries the loan on.

Aircraft and ship radio, walkie-talkies, business radio and unlisted frequencies ask you first,
once for each kind, the first time: a tick with Wavescribe's own sentence
([What Wavescribe asks you, once per kind](#what-wavescribe-asks-you-once-per-kind)). Broadcast
and amateur radio don't. Any frequency a receiver reaches can be heard, as on an ordinary radio:
digital radio too, with "Digital radio: it will sound like noise; Wavescribe has no decoder for
it." beside the button. A wide signal that isn't FM radio is heard in narrow FM or AM, with "A
wide signal that isn't FM radio: you'll hear what an FM or AM radio makes of it." beside it (a
find's `hear_note`, on a scan's, the plan's and a mark's). Then:

- **Details**, under Hear it while it plays, says how strongly it comes in (a word, the dB over
  the noise and a meter) and sets the **Kind of signal** (the band's usual one first), the
  **Squelch** for narrowband FM and AM (**Automatic** opens it for a signal and keeps it quiet
  between them; move it to set a level). It starts at the band's: open on medium wave,
  shortwave broadcasting, the single-sideband bands and digital bands (hiss and all, as on an
  ordinary radio; noise alone is turned down, never muted), automatic on channels where people
  talk in bursts (aircraft, ships, CB, walkie-talkies, amateur FM). Your choice wins. While
  the squelch is closed, Hear it says "Quiet: nothing here is strong enough to open the
  squelch.", with **Open the squelch**, which sets the lowest level. The **Step** is chosen in Now playing, between its ▼ ▲,
  and holds for that band and kind of signal while the page is open. It starts at the band's raster:
  100 kHz on FM (200 kHz in the Americas), 12.5 kHz on most narrow channels, 8.33 kHz in the airband. Where the band plan
  lists the band's channels (PMR446, FRS) it starts at **Channel by channel**: each step goes to the next
  channel of the list. For narrow FM and AM, **Advanced** sets the **Channel width** by hand (the
  band's usual width comes first); another frequency or kind of signal goes back to the usual
  width. One of your stations plays as it is set, so only its level and step show.
- **The keys:** ← and → step the frequency selected, ten steps with Shift, wherever the focus is
  but a text field, a slider, a list, tabs or a dialog; what plays goes with it. ⌥← and ⌥→ jump
  to the next signal below or above that a receiver's window holds, of any kind, passing over
  steady carriers. The shortcuts list
  (`?`) says the same. **Now playing**, at the foot of every page, steps too: ▼ and ▲, or ↓ and ↑
  (Shift for ten; held, they go on), by the step chosen there; its **Next signal** arrows, or ⌥↓
  and ⌥↑, jump as ⌥← and ⌥→ do; Escape or ⌘. stops.
- **Hear whoever talks**, in the view of a band whose channels talk now and then, plays whichever
  channel someone talks on, of those the receiver's window holds; **Skip** leaves out a channel
  that is always busy ([The Radio page](#the-radio-page)).
- **Add as a station**, beside Hear it, makes what you hear a station that runs all the time:
  sound only, transcribed, or transcribed and translated
  ([Adding a frequency as a station](#adding-a-frequency-as-a-station)). The receiver takes the
  gain you heard it at, for all its stations: while it runs others at another gain, you are
  asked first.
- **The gain** is the receiver's own, under its Details in **Radio → My setup**: try it lower if
  strong stations bleed into others.

From a program, `/api/v1/radio/ear` hears a frequency as **Hear it** does, and
`/api/v1/radio/hand/{id}` tunes a receiver by hand, moving it where needed: it scans channels on
it, skips some and adds what it is tuned to as a station ([API.md](API.md)). Both say a closed
squelch as Hear it does (`squelch_words`), with the level that opens it (`squelch_lowest_db`).
Neither confirms a kind of radio: that is its own call.

## Listen only, transcribe, or translate

Every station, from the internet or from radio, has three modes, chosen when you add it and
changed later under **Edit** on its card (in Read, the ⋯ at the head of its column):

- **Sound only:** you can play it; nothing is written down, stored or checked for alerts, and no
  model is needed. A new install can listen before it downloads anything.
- **Transcribe:** written down and checked by your alert rules, not translated.
- **Transcribe and translate:** as above, and translated into your languages as it speaks.

A station can also have its own speech model and translation model: on its card (⋯ beside its
name), **Edit**, under *Advanced*; *Automatic* takes the first installed model that fits its
language, and the shared translator. In a stations file,
`transcribe = false` or `translate = false`; the models are chosen on the page.

## Adding a frequency as a station

On the page: **Add as a station…** in Radio's **Selected** (for a frequency or a mark you
clicked, or one you typed in **Go to**), beside a row of a band's *What's here*, in **Caught**,
or on **Now playing** while a frequency plays. It asks
what Wavescribe does with the station, its name and language and, where its kind of radio asks
first, your tick. An FM station tuned by its frequency alone takes its RDS name once RDS has
it. Once added, one line says where it stands: "Added. Text starts now." while a receiver writes
it, or "Added. It's written whenever a receiver is there." while it waits for one (sound only:
"Added *its name*, sound only. Nothing is written down."). From **Now playing**, on a receiver lent
there to listen or to look, Add as a station sends that receiver, which stays there to write it.

**When the receiver has to move.** A receiver stays where it is if it hears the new frequency
there. If not, it moves to where it hears the new station and every station it already has
(running ones go along, with a gap of about a second). If no place hears them all, nothing
changes until you answer: the page names the stations that would be left out, running or not,
and says which would stop. **Add it to wait for a receiver** adds the new one without moving
anything: it waits, saying so, with **Move Receiver A there**, until a receiver is there. A
station left out isn't deleted: it stays in your stations,
unavailable, with a reason that says where to tune the receiver to hear it again, and it is
still your station: it starts again by itself once a receiver hears it. A receiver's centre, under its
Details in **Radio → My setup**, asks the same question when you change it by hand (**Apply all
the same** or **Keep it as it is**), and so does a watch started on a receiver tuned elsewhere.
Such a station says *receiver tuned elsewhere* in its column in Read, and there and on its card
**Move Receiver A there** moves the receiver back and starts it, asking first if that leaves
others out. A station that is switched off is never in the way. A receiver can't hear a
station when the frequency is outside the 2.2 MHz or so it hears, or (narrowband) on its very
centre, where every dongle has a spike of its own; for a watch, when any channel of its window
is outside.

**When no receiver is there.** Adding always saves the station. One on any receiver that no
receiver hears where it is now is kept and waits, with one line saying so: "Waits for a
receiver at 104 MHz: none is tuned there now. Move Receiver A there." **Move Receiver A there**
on its card does that; and it starts by itself whenever a receiver gets there, however it got
there.

**On a receiver lent elsewhere.** With one receiver, it is often lent to Hear it or to a look
somewhere else when you add what you hear there. Where it is now is what counts: adding a
station its window hears there keeps it there, as **Keep receiver A here** would (a move of
yours, its new saved place), so the station is written at once. The stations it no longer hears
stop, said in the usual line with **Undo**; with **Don't ask again** ticked nothing is asked
first. Adding on a
receiver lent where its window doesn't hear the station sends it back first, then goes on as
above. The answer says which receiver writes the station now (`receiver`), or none while it
waits.

From a terminal, `wavescribe api tune …` adds it (`POST /api/v1/radio/tune`). `wavescribe
radio tune` only listens and prints what is said, adding nothing:

```sh
uv run wavescribe radio tune a 446.00625 --language es-ES --acknowledge
uv run wavescribe radio tune a 145.5 --language de-DE        # amateur: no confirmation needed
```

In a stations file:

```toml
[[station]]
id = "repeater"
name = "Local repeater"
language = "de-DE"
device = "a"
mhz = 145.6            # any frequency; `fm_mhz` is for broadcast FM
# mode = "nfm"         # wfm, nfm or am; by default from the band plan
# channel_khz = 12.5   # the channel width, 2.5 to 30; 12.5 for NFM and 8.33 for AM unless set
# squelch_db = -40     # a fixed squelch level; by default it opens on a carrier by itself
```

### Your own walkie-talkies

This is for your own radios. Other people's conversations are protected by law in many
countries.

Walkie-talkies are private radio, with business radio and anything no band plan lists: by
default Wavescribe shows it live and keeps nothing. Each step below is your own choice,
recorded, and each can be taken back.

1. **Listen.** On Radio, click the channel: a find on the dial, or type its frequency in
   **Go to**. Before **Hear it** or **Add as a station** does anything, the tick for private
   radio shows with them, never ticked for you, with Wavescribe's sentence and the warning
   beside it; tick it. From then on private radio is heard and found like any other kind.
2. **Add the channel as a station.** **Add as a station** writes it whenever a receiver covers
   it: **Sound only**, **Transcribe**, or **Transcribe and translate**. Its words show live in
   Read and aren't kept ("Shown live · nothing kept").
3. **Keep its words.** Settings → **Storage and privacy** → *What's kept of each kind of radio*:
   in the **Private radio** row, choose how long under **Kept for**. The sentence for keeping
   more shows under it, unticked; tick it. Its lines are then written and found by search, and
   what a watch catches on it is listed in [Caught](#catching-radio-that-only-talks-now-and-then).
4. **Let it leave.** In the same row, turn on **Leaves this machine** and tick its sentence; then
   the text feed, webhooks, mesh messages and other Wavescribes following this one can have it
   ([FEED.md](FEED.md)).
5. **Let the assistant read it elsewhere.** Writing speech down and translating it always
   happen on this Mac; only the assistant (questions, summaries, rules in words) can run in
   another place (Settings → **Languages** → **Where models run**). There, **What may go
   online** lists each kind: private radio stays here until you switch it on, which asks for the
   tick of step 4 first if it isn't given, with the warning beside the switch.

Each confirmation is listed under its kind in *What's kept*, with **Take back** and, beside it,
what taking it back would do now:

- taking back listening switches its stations and watches off (they stay listed) and stops Hear
  it and the hand tuner where they play it, and its marks go quiet on the dial again; nothing is
  removed. It holds at once: nothing listens to that kind after it. A scan, by hand or Hear
  whoever talks, leaves that kind's channels out and goes on with its others, or, with none
  left, stops where it is. A receiver listening to it for a moment stops and keeps nothing of
  what it heard, and a moment you asked for just before ends and says so;
- taking back keeping more keeps nothing of it again, and within a minute removes what was
  written of it: its lines and their translations and sound, what was caught on it, and where
  and when it was found (its finds stay on the page until Wavescribe stops); alerts heard on it
  keep only that they were raised. Because it removes, **Take back…** first shows that whole,
  with **Take it back and remove what was kept** (**Take it back** when nothing would be
  removed) and **Leave it**. To keep less from now on without removing what is there,
  change **Kept for** or **Audio kept** under *What's kept* instead: a shorter time removes only
  what is older than it;
- taking back letting it leave stops it leaving, its alerts included (amateur radio's still
  leave without their words, as they do by default), and going online with it; nothing is
  removed, and what has already left can't be called back.

A confirmation written in the stations file is taken back by taking it out of that file.

From a terminal: `wavescribe radio confirm private listen` (and `keep-more`, `send-out`;
`--withdraw` takes one back, and asks once first for `keep-more`),
`wavescribe radio kept private --days 7` and
`wavescribe radio kept private --leaves`
([COMMANDS.md](COMMANDS.md#wavescribe-radio-confirm)), and `wavescribe jobs online private on`
for the assistant, which prints the kind's warning first and, until you have confirmed letting
it leave, changes nothing ([COMMANDS.md](COMMANDS.md#wavescribe-jobs-online)). From a program:
`POST /api/v1/radio/confirmations/private/listen` (and `keep_more`, `send_out`),
`POST /api/v1/radio/policy/private` for what is kept, and `POST /api/v1/online/private` for
going online ([API.md](API.md)).

### Which receiver writes a station

A station that is switched on is *yours*: whichever receiver hears it writes it, and while none
does it waits, listed with the reason (`waiting` in the page's station list: `no_receiver`, or
`held` while a scan, or the hand tuner tuned outside the stations' window or to another gain,
has the only receiver that would). It is never stopped for good by a receiver moving away: it starts again when a
receiver hears it. A receiver lent to Hear it or to a look elsewhere writes the stations its
window holds where it is now, its saved place kept for when it goes back. Starting a station
never answers yes while nothing runs: one that waits says why (`waiting_why`), and one whose
receiver a scan, a check of its setup or being set aside has is refused with those words. Listening by hand inside the window the stations use shares the receiver:
they go on, and start there as usual.

- `device = "any"` puts a station on whichever receiver hears it: the one already writing it
  keeps it while it still hears it (a move that still hears it, or another receiver coming
  back after a scan, doesn't take it over); otherwise the one that has been where it is
  longest. A station with a frequency and no stream or other source is on any receiver by
  itself, once there are receivers. If its kind of radio needs your confirmation and nothing
  gives it (`acknowledge`, `[radio.confirmed]`, or a confirmation for the kind), it is listed
  switched off until you confirm it, rather than stopping the file from loading.
- `device = "a"` pins it to receiver A: A writes it whenever A hears it, and moving A away from
  it is refused until you move it anyway. Another receiver that hears it writes it meanwhile.
- `pin = true` on a `device = "any"` station keeps some receiver on it in the same way.

**When a receiver drops out.** A receiver whose dongle is unplugged, is held by another program,
or ends without sending anything writes nothing until it can run again. Its stations go to
another receiver that hears them; failing that, a free receiver (one writing nothing) is sent
where it hears them (a move of the server's: Undo takes back only your own moves, so it neither
undoes this nor forgets your last one), pinned stations too, whether the receiver is unplugged
or another program holds it; failing that, they wait with the reason
(`waiting`: `unplugged` or `held`; `waiting_why` in words: "Receiver A isn't plugged in.",
"Receiver A is in use by another program."; `waiting_on`: that receiver's id, the one the Radio
tab lists the station under). A station that more than one such receiver would hear waits for
its pinned receiver first, else the one it was last on. While a station waits for it the
dongle is tried again, soon at first and then every 10 seconds (on macOS it isn't opened while
the USB registry plainly says it's still gone or held, as below). The log
(`data/logs/wavescribe.jsonl`) says the trouble when it starts, when it changes (unplugged, then
held) and when it ends, and once an hour while it lasts (`receiver_still`, with the tries since
when), never at each try: what rtl_sdr says is copied once, and a try that sends nothing logs no
connect or disconnect. A receiver's trouble stays until it really sends samples again, whether
or not anyone looks: one nothing waits for is looked at every 10 seconds, on macOS from the
USB registry without opening it (it is opened only once it is there and no other program has
it). Only a plain answer keeps it from being tried: no USB device has its serial, or another
program holds it. Where the registry can't tell (two dongles that share a serial, a stick sold
under ids of its own, a receiver written as an index) or can't be read, it is tried. A receiver
whose serial another dongle on USB has too is the header's problem (and Health's, and
`/api/v1/status`'s) until each has its own: "Receiver A shares its serial with another receiver
on USB, so the two can't be told apart: either may be opened for Receiver A, and which one may
change when they are plugged in again; the other can't be used. Give each its own serial (the
hardware guide says how), then plug them in again." (The rtl tools open the first dongle with
the serial that USB lists, and the order can change as they are plugged in.) The dongles offered
under My setup each say `shared` when another has their serial, and the page offers no **Use
it** for them. Adding a receiver by such a serial through the API or `wavescribe api
add-receiver` still works, and its answer says the same sentence as `warning`, with `guide`
pointing at the hardware guide's steps. When it
comes back, the stations still waiting for it start on it, a station pinned to it
moves back to it even if another receiver wrote it meanwhile, and a station not pinned to it
that another receiver already hearing it took over stays on that receiver. A cover is
temporary: once the receiver it was for runs again (plugged in again, or let go by the other
program, and it has really sent samples) and hears them where it is, the stations a receiver
was sent to cover go home to it, pinned or not, and the
receiver sent goes back where it was, as it does whenever it writes nothing there (they also
stopped, say). It stays where it is if you moved it, pinned one of those stations to another
receiver, or added a station of your own there meanwhile; a scan, the hand tuner or its own
trouble only delays it. When you move a receiver while it covers (in the narrow list, by
`POST /api/v1/receivers/{id}/move`, Undo, or its centre under its Details in Radio → My setup) and
the receiver it covers for is still out, your move stands: it isn't sent back to those stations
while it stays where you put it. Another free receiver may cover them; if none is free, they wait
for their own receiver and say why (`waiting_why`: "Waits for A: you moved B, which was covering it,
elsewhere."), and the move's answer lists them (`waiting`). Your next move of that receiver (Undo
included), tuning it by hand, or a scan you start with it ends this: it may then be sent to cover
like any free receiver. It ends anyway when the receiver it covered for comes back (its stations go
home), and it isn't kept across a restart (after one, a free receiver may be sent again). After a
restart nothing changes until it is known whether the receiver it covers for runs (it sends samples,
or the USB registry says it is gone or held): meanwhile the stations stay with the receiver sent.
Before a free receiver is sent to cover, the USB registry is asked about the free ones (on
macOS, without opening them): one it plainly says is gone or held by another program is never
sent, and shows that trouble from then on. Until it goes back, its `covering` in
`GET /api/v1/radio` and `GET /api/v1/receivers` says for which receiver and where to
(`{"for": "a", "back_to_mhz": 145.0}`, else `null`); while it can't run itself, it covers for
nobody and says `null`, though it still goes back once it runs. The log says `kept_returned`
when it goes. Your own scan or tuning by hand is no dropout: it pauses the stations of the
receiver it takes, on purpose, and no free receiver is sent for them; they wait (`held`,
"Receiver A is used by a scan.") and start again on it when the scan or the tuning ends. A look
around gives a receiver up instead (above). A dongle that stays open but sends nothing for 5
seconds is restarted while its stations go on (`stalled` meanwhile). Each receiver's `trouble` in
`GET /api/v1/radio` and `GET /api/v1/receivers` says which: `unplugged`, `busy`,
`stalled` or `failed` (ended without samples for another reason). A free receiver looked at
that can't run is let go, its waterfall says why (`trouble`), and it is tried again no sooner
than 10 seconds later.

**Removing a receiver.** `DELETE /api/v1/receivers/<id>` removes one added on the page,
plugged in or not, and is refused while any station is its own (the station names it) and for
one set in the stations file. Each receiver in `GET /api/v1/receivers` has `stations`, those
listed under it now, and `assigned`: its own stations wherever they run or wait now (another
receiver may be covering them), each with `id`, `name` and `origin` (`page`, or `file` for one
set in the stations file). My setup's Remove for a receiver that isn't plugged in removes those
stations first, after saying so; what they wrote down stays.

**Moving a receiver.** `POST /api/v1/receivers/<id>/move` with `center_mhz` moves it at
once (`center_mhz` in MHz, within what the receiver tunes: a value given in Hz or kHz is refused
with the MHz it meant). The stations it still hears go along without restarting (a gap of about
a second while the dongle retunes); those it leaves stop, still your stations, and those it comes to
start. The answer says which stopped (`stopped`), which started (`started`), which another
receiver writes now (`handed`, with `to`), and which should have started and didn't (`failed`,
with `why`); it names a free receiver that could take over what stopped (`instead`, with the
centre it would go to), and gives `undo`, where it was. `waiting` lists the ids of the stations
the move left waiting for their own receiver: those of a cover it ended (the receiver was sent to
cover for one that is still out) that no other free receiver is to take; it is `[]` otherwise.
It says what then happens: the stations it names wait, the others are written (while listening
is paused, from resume on). `POST /api/v1/receivers/<id>/undo` puts it back where it was
before your last move of it, and answers the same way; the server's own moves (a cover, and its
return) aren't undone, and with no move of yours to undo it is refused. A move that would
stop a pinned
station is refused (code `pinned`, naming them) unless the body has `force: true`, and a move
of a receiver a scan has, or that is listened to by hand (even inside its window), is refused
with 409 and code `held` (`holder` says which): move it once that is over or stopped. The new place
is saved once the receiver has stayed there two seconds, so going from place to place doesn't
rewrite the settings at every step. While listening is paused a move starts nothing: what it
would start waits for resume (`paused` in the answer). The centre field under a receiver's
Details in **Radio → My setup** still asks first, as above.

`POST /api/v1/radio/tune` with `device: "any"` keeps the frequency on whichever receiver
hears it, and moves none: the answer's `receiver` is the one writing it (`id`, `center_mhz`,
`moved`), or null while it waits. One that no receiver hears where they are is saved all the
same and waits (`waiting_why` names the move that starts it), as any station added on any
receiver is. A receiver lent elsewhere whose window hears it, named or any, keeps the loan as
its place, so it is written at once (`loan_kept`: what that stopped, its line, and the move's
undo).

**A receiver's waterfall.** While a receiver runs (for its stations, the hand tuner or a
monitor), it also watches its whole window: it notes what transmits there, and keeps a
waterfall of the last ten minutes, eight lines a second, from the moment it has learnt the
noise floors where it is (about a second after it lands; `session.settling` in
`GET /api/v1/radio` until then). It only watches what the receiver takes in anyway, and
falls behind before the stations do: when the receiver is busy it skips the waterfall, never
the stations' audio. `GET /api/v1/receivers/<id>/waterfall?since=<t>` gives the lines
after `since`, never older than 30 s (the last 30 s without it), lowest frequency first:
`rows` are `[t, line]`, `line` the base64 of 1024 bytes from `lo_hz` to `hi_hz`, each byte
`floor_db + byte × step_db` (-120 dB and 0.5 dB a step) up to 254; 255 is no value, as where a
token may not be given the kind of radio there ([API.md](API.md#what-a-token-sees)). A move
starts these lines afresh
where the receiver lands (`moved_at`); the page keeps what it drew before, at its own
frequencies. A receiver nothing runs on is opened while someone looks
at its waterfall, at its saved centre and gain, and let go 10 s after the last look
(`viewing: true` meanwhile); whatever started on it meanwhile goes on. Nothing of such a look is
written. It is never opened while listening is paused (`paused`), while another program has the
dongle (`held_elsewhere`), or while a scan or the hand tuner has it, and it gives way to them at
once. While a look around holds the receiver, `looking` says what it does with it
(`"sweeping"` or `"naming"`, else null): a sweep takes in no IQ, so there are no lines, but
naming the FM stations does, and the lines are drawn from that IQ as from any other, eight a
second, each group of stations named together a new place (`moved_at`).

`GET /api/v1/radio` gives per receiver `tunes_mhz` (the ranges its tuner reaches, as
a list: some tuners have a gap), `session` (`settling`, and `deaf` with why, while it runs),
`hears_nothing` and
`tuner` (not asked yet: null, `tuner_checked: false`), and the groups of bands to look around
in (`groups`: `classes`; choosing one asks nothing).
`hears_nothing` (here and in `GET /api/v1/receivers`) is null, or `{"since": <Unix time>}`
when a receiver whose window holds at least 2 MHz of broadcast FM has heard nothing in that part
for 5 minutes: no station and no steady carrier in any settled look. FM has stations almost
everywhere people live, so the likely cause is an antenna that isn't connected or doesn't suit
the band. `since` is the first of those looks. While the receiver is deaf, settling or away, the
clock stops: that time neither counts nor clears it. The first look that holds anything there
clears it, and so does a move. It is never said in any other band, DAB and DVB-T included: few
DAB blocks are used in any area, and a DVB-T multiplex is wider than the window.

**Hearing a frequency (the ear).** `POST /api/v1/radio/ear` with `mhz` (and `mode`, `squelch_db`,
`receiver` if you want only that one) plays a frequency at `/audio/ear.pcm`, the same raw audio
as a station's. `squelch_db` left out takes the band's (`hear_squelch` in the band plan: open,
-99, on medium wave, shortwave broadcasting, single-sideband and digital bands; else automatic);
null chooses automatic, a number a fixed level in dBFS. One plays at a time: a new one replaces it on the same audio. It plays on a
receiver that runs already and whose window holds the frequency, beside its stations; else a
free receiver whose window holds it where it was left is opened for it, as a waterfall you look
at opens one (not while listening is paused, nor one another program, a scan or the hand tuner
has), and let go when the ear stops unless something else started on it meanwhile. Where none
holds the frequency, it borrows one that can tune there, as Hear it does: at a centre of its own,
its saved centre untouched, back when the ear ends. One that would stop something goes only with
`take: true` (or with `radio.ear.take` "always"), else the play is refused with code
`would_stop`, saying what would stop; one a look around or a scan has is refused with `looking`
(`stop_look: true` ends it first), one set aside with `set_aside`, one the hand tuner or another
program has with `held`, and with `no_receiver` and `nearest` null when none tunes there. Where one
holds it but can't be opened, the code is `no_receiver` with `nearest` null, `receiver`, and
`trouble` (`unplugged`, `busy`, `failed`, or null), and the sentence says what to do: "Receiver C
hears those channels, but it isn't plugged in: plug it in, then try again." Where one of your
stations is on the frequency, its own audio plays and nothing more is demodulated. A frequency that
isn't one of your stations needs listening to its kind confirmed: it is refused with 409 and code
`acknowledge`, with `confirm`, the call that confirms it (`POST
/api/v1/radio/confirmations/{kind}/listen`, an admin token's own); an `acknowledge` in the body is
ignored ([What Wavescribe asks you](#what-wavescribe-asks-you-once-per-kind)). While it plays it
keeps its receiver on. Nothing of it is written. `GET /api/v1/radio/ear` says what plays: `mhz`,
`mode`, `receiver`, `kept` (the station whose audio it is, or null), `privacy`, `band`, `retention`
("not kept until you add it": nothing the ear hears is kept, on any kind of radio), `signal_db`,
`squelch_open`, `squelch_words` (while its own squelch is closed: "Quiet: nothing here is strong
enough to open the squelch."; else null), `squelch_lowest_db` (-99, the level that opens it:
`POST` the same frequency with it to open the squelch; null for broadcast FM and a station's own
audio, whose squelch is the station's), `rds`, `over_floor_db` (how far the frequency stands over its receiver's floor, in
dB), `hears` (`noise` under 6 dB, `clear` from 18 dB, `weak` between; in wide FM `weak` only when
the audio also sounds hissy, and `clear` when that isn't known yet; a new word is said once it has
held for a second, and a level must pass a threshold by 3 dB to change it), `nearest_mark` (while it
hears only noise: `freq_hz` and `name` of the nearest station on the air in the same receiver's
window that may be heard, or null: a kind that asks first once you have confirmed listening to it,
and never digital radio, which nothing decodes), and `stopped`: it stops by itself and says why,
`moved` when its receiver no longer holds the frequency, `unplugged` when the dongle went away,
`replaced` when a scan, the hand tuner or another program took the receiver, `unheard` when nothing
has listened to `/audio/ear.pcm` for 30 s (a page closed while it played leaves no receiver running
for it). A pause stops it. `DELETE /api/v1/radio/ear` stops it. The page's status event carries it
as `ear` on this machine only; another machine sees no `ear` and can't hear it.

**Hearing whoever talks (the ear's scan).** `POST /api/v1/radio/ear/scan` with `freqs_mhz` (a
list) and `mode` (`nfm` by default, `am` or `wfm`), and if you want them `channel_khz`,
`threshold_db` (10: how far over the floor a channel counts as talking), `hold_s` (2: how long
it stays on a channel after it goes quiet) and `receiver` (only that one, as for
`POST /api/v1/radio/ear`; `device` works too),
plays whichever of those channels someone talks on, at `/audio/ear.pcm`, and answers
`{"ear": …}`. It replaces what the ear plays. It is the hand tuner's scan: every channel is
looked at in one FFT per block, about four times a second, and the ear's demodulator goes to
the strongest one over the threshold. It runs on one receiver where it is now, never moved:
the one the ear plays on if its window holds any of the channels, else the one whose window
holds the most, ridden beside its stations if it runs or opened where it was left if it is free,
as for a single frequency. Channels outside that window, or on its centre, are left out and
counted (`skipped`), and so are channels of digital radio, wherever they are, since nobody can
be heard talking there (`skipped_digital`); a list of nothing else is refused with code `fact`
and `kind`. Refused with code `band` when no receiver's window holds any ("None of
those channels is in what receiver C hears now (444.800 to 447.200 MHz).", with `nearest` as for
`no_receiver`), `looking` when only a receiver a look around has holds them, `held` (409, with
`holder`) when only one a scan, the hand tuner or another program has does, `no_receiver` when
only one that can't run does, and `acknowledge` once per kind not confirmed, as for a single
frequency.
While it runs, `GET /api/v1/radio/ear` adds `scan`, as the hand tuner gives it (`freqs_mhz`,
`mode`, `threshold_db`, `hold_s`, `holding_mhz`: the channel someone talks on now, or null;
`locked_out_mhz`, `hits` and `levels` per channel, `seconds`), `skipped` and `skipped_digital`;
all three are null otherwise. `mhz` (and `privacy`, `band`) is the channel the ear is on: the one talking, or the
last that did. `POST /api/v1/radio/ear/scan/lockout` with `mhz` and `on` (true by default) skips
the nearest channel, or stops skipping it; skipping the one the ear is on sends it to the first
channel not skipped. A channel on one of the receiver's spurs starts skipped.
`DELETE /api/v1/radio/ear/scan` stops the scan, and the ear goes on hearing the channel it is on.
The scan ends whenever the ear does (each `stopped`, a pause, `DELETE /api/v1/radio/ear`, a new
`POST /api/v1/radio/ear`); a move of its receiver that keeps the channel the ear is on keeps the
channels the new window holds, and counts the others in `skipped`. A look around never takes
its receiver. It runs in the receiver's own block callback: no thread or timer of its own.

**What the receivers saw (marks).** Each running receiver's watch leaves *marks*: a place where
something was seen, with its width, its kind (`wide`: a broadcast station or a digital block;
`narrow`: a voice on a channel; `am`: a carrier in an AM band), its times and its kind of radio,
never its sound; its `ladder` may quote the latest kept line of one of your stations there. A mark is the same mark each time something is seen there again. A
station that is on all the time and is then missed in three looks over at least 30 s (a
receiver looks every 15 s once its window has settled, never while it is deaf) becomes a
*ghost*: "not seen since …"; one first seen weaker than 10 dB over the noise never does, nor
does a channel that only talks now and then: that is *quiet now*. Steady carriers are counted,
not marked. Where a band's plan has only wide signals (broadcast FM, DAB, DVB-T) a narrow
signal is never marked: one that stays is counted with the steady carriers, one that passes is
nothing. Where it has only narrow channels (airband, marine, PMR446) a wide signal, a strong
station's image or the receiver overloading, is never marked either: it is counted apart. `GET /api/v1/radio/marks?lo=<MHz>&hi=<MHz>` (and `&receiver=<id>` for what one
receiver covers) gives the marks there, lowest first: `id`, `freq_hz`, `kind`, `width_hz`,
`privacy`, `band`, `state` (`here`, `active` while a channel talks, `quiet`, `seen`, `ghost`),
`rung` (how far it is identified: the ladder's, below), `steady`, `first_seen`, `last_seen`,
`last_active`, `seen_looks`, `missed_looks`,
`name` (yours, from the heard catalogue, on any kind of radio, or the name a station
sends), `held_by` (the running receivers whose window covers it now), `new` (it
appeared while its place was being looked at: false for what is first noted in a window no
mark was known in before its place has had five minutes of looking, which may have been on the
air all along, for marks read back from the store, and for one you ignore), `ignored` and
`ladder` ([How far a find is identified](#how-far-a-find-is-identified)); with
`steady_ignored` (the steady carriers counted there), `wide_ignored` (the wide signals out of
place there, in a band with only narrow channels, in each receiver's latest look) and `looks`
(each running receiver's latest
look there: `receiver`, `lo_hz`, `hi_hz`, `t`, `settled`, `deaf`) and `let_go` (marks let go
this run because of the cap below). Private radio is only `seen` until listening to it is
confirmed; digital services show their state like any other. `DELETE /api/v1/radio/marks/<id>`
forgets a mark until it is on the air again.

What a sweep finds is marked too: a look around ([Looking around](#looking-around)), and a scan
of a band (a scan of the whole tuner range or of a range you type is not). Each find counts
once, as if a receiver had seen it in one look: a broadcast station or a digital block is a wide
mark, seen once; a narrow signal is a channel that talked when the sweep passed, so it is *quiet
now*, last active then. A sweep says nothing of what it didn't find: it misses nothing, so it
never turns a mark into a ghost (it brings one back when it finds it). What it finds where
nothing was found before is New, as on a first look around; only a find at a place a receiver
had looked at for five minutes first counts as having come on the air while watched
(`appeared`). Each finished stretch and each receiver's latest look also say what they brought,
for the line under the lane: what is new, back on the air, still there and not seen just now
(`news` in `GET /api/v1/radio/marks`). A find outside every running receiver's window is a mark at rest that no receiver holds
(`held_by` empty); hearing it means moving a receiver there. A wide mark a sweep made can become
a ghost only once a receiver has seen it itself, since a sweep sees weaker stations than a
receiver's watch notes. The same rules hold as for a receiver's marks: a narrow signal among
broadcast FM's wide channels is no mark, a wide signal in a band of narrow channels is no mark
but is counted in `wide_ignored` (from the latest sweep there, where no running receiver looks),
a narrow signal inside a wide one is part of it, the receiver's own spurs are never marks, and
private finds stay in memory only, by default.

Marks are kept in the store for as long as their kind of radio keeps text
([You decide what is kept](#you-decide-what-is-kept)): private radio, kept nowhere by default,
is forgotten when serve stops; digital radio's are kept like broadcast stations' by default.
Marks read back after a restart are "seen" until a
receiver sees them again.

At most 2,000 marks are kept. Past that, the narrow and AM marks seen longest ago are let go
first, then wide ones seen longest ago; a mark on the air now, or talking now, never is. A mark
let go is gone from the page and, at the next save, from the store, but its place is remembered
(at most 10,000 places, kept like the mark was, for as long as its kind of radio keeps text):
heard there again, it is the same mark, with its first sighting, and not new. A mark you
dismissed is not remembered when it is let go.

### How far a find is identified

Each mark, and each find of the heard list (`heard` in `GET /api/v1/radio`), carries its
`ladder`: four rungs, each saying only what was measured, in words the page shows as they are.

1. **Where:** the band the region's plan lists there, with its channel. It describes the place,
   not the signal.
2. **Shape:** what the receiver's own spectrum shows. A receiver keeps its last four seconds of
   spectrum and measures the shape of each wide signal at each look (every 15 s) and of a narrow
   one when a transmission ends: "Wide and steady, like a broadcast station", "Narrow, in short
   bursts", "Narrow and steady, no gaps", "Very short bursts, again and again", "Wide and flat on
   top, like a digital block". A find only a sweep saw says "Wide, as one pass saw it" (`swept`).
3. **Sound:** only where something listened. One of your stations running on it gives what its
   speech/music gate let through (speech, music), the language you set on the station (never a
   guess), and its latest line with its translation. A free receiver staying on it gives what
   it heard while it [listened for a moment](#listening-for-a-moment): speech, music or both,
   and, where a speech model that tells languages apart is loaded already, the language it
   sounds like ("sounds like", never "is"); never words. An FM station's programme type (RDS) says
   talk or music. Digital radio says "Digital radio: it will sound like noise; Wavescribe has no
   decoder for it.", as beside Hear it; bursts too short for speech say so.
4. **What it is:** **Confirmed** only when the station sends its own name (RDS: read by one of
   your stations, a scan, or a receiver listening for a moment). A name you gave
   it says so and never confirms. Otherwise **Looks like**, from the place, the shape and the
   sound ("A talk station in French. It sends no name, so it stays unnamed"), or **Unknown, so
   far**, with what to try (`try`): nothing listed at that place, or a steady line with nothing
   on it.

A rung not reached says why: "Listening…" (a receiver covers it now, or a station on it runs),
"Listening for a moment…", "A receiver here listens to it for a moment soon", "Nothing heard
while a receiver listened for a moment; it listens again now and then", "Needs a receiver to
stay here", why the receiver here can't listen to it and the ways out (it is busy with other
work, or may not or can't listen to this one: below; "Receiver A is held by a look around, so
it can't listen to it by itself now. Press Hear it to listen yourself, or free a receiver."), or "Waits for your tick: listening to aircraft and ship radio asks first"; rung 4,
until something says what it is, "Not identified yet". Nothing opens
or moves a receiver to learn more by itself: add the find, listen to it, or move a free
receiver there (on Radio, **Stay here**).

`ladder` holds `status` (`id`: `seen` "Seen; not heard yet", `heard` "Heard; still learning what
it is", `confirmed`, `looks_like` or `unknown`; `words`; `try`), `rungs` (each `n`, `name`, and
either `says` or `waits`: `reason` (`listening`, `probing`, `next`, `quiet`,
`needs_receiver`, `needs_keeping`, `asks_first`, `not_yet`) and
`words`), `rung` (the highest that says something), `short` (the few words a label shows after
the frequency: the name the station sends or you gave it; else what was heard, as "speech,
French", "music and speech", "music" or "talk" (its programme type),
"digital", "short bursts"; else "listening…" while a station on it runs or a receiver listens
for a moment; else null), `name_from`
(`station`, `you` or null), `swept`, `ignored`, and `stay_teaches`: what a free receiver
staying on it would add by [listening for a moment](#listening-for-a-moment), before one is
there: `name` (broadcast FM: its sound, and its name if it sends one), `sound`, or `shape` (it can't or may not listen: digital radio, data
bursts, a kind not confirmed, or the music filter not on this Mac).

### Listening for a moment

A receiver whose window covers a find that isn't one of your stations listens to it for a
moment, to fill its sound (rung 3) and, on FM, its name (rung 4) without it being added as a
station. It demodulates the find from what the receiver takes in anyway, as one of your stations
would, until it has 8 seconds of sound (a narrow channel only while someone transmits, and 16
seconds at most). That sound goes to the speech/music detector, which tells speech from music,
and where it heard speech, to the language identification of a Whisper model already loaded on
this Mac; then it is let go. On FM it also reads the name the station sends and its programme
type.

- **When:** at a receiver's look (every 15 s), as a narrow transmission starts, or as soon as
  10 seconds have passed since the last; one at a time on a receiver. Every wide find in the
  window takes its turn, also a weak one the receiver sees only now and then, the least tried
  first. A find is listened to until its sound is known (and on FM its name, or three tries),
  then again every 10 minutes. One under 10 dB that three listens taught nothing says so as a
  fact ("Listened 3 times: too weak here to tell what it is…", with what may help) and isn't
  listened to again until it comes in 6 dB stronger or a receiver is moved onto it. The log says each one's start and end (`probe_started`,
  `probe_ended`: listened or stopped), what the detector heard (`probe_heard`), what it
  dropped unjudged because listening to its kind was taken back (`probe_dropped`, without
  where), and why none starts when one could (`probe_waits`: settling, behind, deaf, or nothing due), as it changes.
- **When you ask:** asking for a moment's listening to a find (**Listen for a moment** in
  Selected and under At … MHz on a phone, `POST /api/v1/radio/moment`,
  [`radio moment`](COMMANDS.md#wavescribe-radio-moment)) puts it first on a receiver whose
  window takes it in, at that receiver's next chance, even when it isn't due or was too weak to
  tell; it waits two minutes for that, then says it was missed. Listening to its kind taken
  back meanwhile, it ends at once and says so. If the page gets no answer about it for a while,
  it stops asking and says so; press **Listen for a moment** again. It
  goes by the same rules as below: the same receivers, the same kinds, no words or sound kept;
  what it heard is kept with the find, as a probe's is. Where no receiver takes it in, or none
  is free, it says so and the way there (put a free receiver on it, or Hear it); it never moves
  one. What it heard is said as on the find (`GET /api/v1/radio/moment?mhz=`), and where
  it heard speech and the find isn't one of your stations, with the offer: "Sounds like French.
  Add it as a station in French?", or with no guess "Speech heard. Which language is spoken?".
  Adding is yours to do, and with no guess it asks the language first. A kind of radio you
  haven't confirmed you may listen to shows its sentence to tick first, never ticked for you.
  The kind is the find's own, the one it is held and shown under, which can be stricter than
  its place's (after a change of region, say): that kind's confirmation is asked, and a
  program is told of it only where it is given that kind. Listening by hand (Hear it, the
  Listen tab) follows the band plan where you are; what a find keeps and shows follows the
  kind it is held under, which a change of region never loosens.
- **Where:** only on a receiver that is on already and either free or writing stations: a
  receiver writing stations lends the window it holds for them, and the find is taken from it
  with no retune, so its stations lose nothing. Never on one tuned by hand, under Now playing,
  held by a scan, watching a spectrum, or while listening is paused; a look around's walk lets
  each window's finds be listened to while it dwells there. It never
  opens, moves or holds a receiver, and it stops as soon as the receiver is needed, moves, or
  falls behind (its stations always come first).
- **What:** it listens to broadcast radio and radio amateurs; to aircraft and ship radio, and to
  walkie-talkies, business radio and unlisted frequencies, only once you have confirmed you may
  listen to that kind; never to digital radio, data bursts or a digital block, nor in a
  single-sideband band. Medium wave and shortwave broadcasting are heard as AM, on the band's
  own AM channel (9 kHz wide; 10 kHz on medium wave in the Americas). A look around doesn't go
  to shortwave yet, so a shortwave find is listened to only through a receiver you put on that
  window yourself (on Radio, Stay here), or when you ask.
  On those it
  learns whether someone speaks or music plays and, where someone speaks and a speech model
  that tells languages apart is running already, the language it sounds like: a guess, never
  the station's language.
- **The language:** only where a Whisper model is already loaded for your stations (as their
  speech model or to re-check their lines): it never loads one, downloads one or adds to the
  memory a model takes. It waits behind everything your stations send to that model, one at a
  time. Its answer counts only when Whisper gives that language a probability of at least 80 %:
  then the find says "speech, sounds like French". Below that it is unsure and the find says
  "speech", with no language, as it does where no Whisper is loaded. Eight seconds of radio are
  often unsure, most of all between close languages. The log says each answer and how sure it
  was (`probe_language`): on broadcast radio the language, or `unsure`; on any other kind only
  whether a guess was made (`guess`: `made` or `unsure`), never which language.
- **What it never does:** it plays nothing, writes no sound, stores no text and makes no line:
  nothing goes to the station list, the feed, an alert or a webhook, and nothing leaves this
  Mac. It keeps no words and no sound. It loads no model but the speech/music detector's (only
  where that is on this Mac already), never one to tell a language. What it learnt is held in
  memory for this run, and whether it heard speech or music, with the language it sounds like,
  is kept with the find, as long as that kind of radio keeps its finds (private radio's for
  the run only, by default), so the find still says it after a restart. Where it can't listen
  (the detector isn't downloaded, the receiver is busy), adding the find as a station is what
  lets Wavescribe hear it.

What it costs on an M1 Max: about 0.55 s of one core for an FM probe (7 % of a core while it
runs, the RDS decoder included), 0.3 s for a narrow one, 0.16 s for an AM one on shortwave
(2 % of a core; measured on the stand-in receiver, not on air), 7 ms for the detector, and 17 MB once
for the detector's model; at most one probe every 20 seconds or so on each receiver while
finds are new, then a few an hour. Telling a language costs no memory more (the model is loaded
already) and a moment of the speech model's time; how long wasn't measured.

**Ignoring a find.** `POST /api/v1/radio/marks/<id>/ignore` ignores a mark, and `DELETE` on
the same address takes that back. Ignoring only stops its "New here" on the dial: it stays on
the scale, its ladder goes on, and nothing else changes, since nothing else announces a find.
It is kept as the mark is (private radio for the run only, by default).

### Found

**Found** lists every place where something was found, newest first: its frequency and band,
what was learnt about it (a shape, speech or music, a name) and its state: on the air, quiet now,
seen at a time, or not seen since a time. Places you save by hand to look at later are listed
too, marked as yours, with a name and a note if you give them ("voices here at night"), whether
or not anything was found there yet. Saved is not listened to: a saved place is never written or
watched, receivers tune there only when you look again, and your stations stay a separate list. From it you can forget a place (its find and its heard-list entry, as a
ghost is forgotten until it is on the air again, and that you saved it) and look again at chosen
places only. What each kind of radio keeps rules it as it rules the finds: private radio's for
the run only by default; a place you save by hand is your own note and is kept like one.

The API does the same (`GET`, `POST /api/v1/radio/found`, `DELETE /api/v1/radio/found/{id}`,
`POST /api/v1/radio/found/check`), and so does [`radio found`](COMMANDS.md#wavescribe-radio-found).
A token gives only the places of the kinds of radio it may be given, as for the marks.

### What happened on the radio

Wavescribe notes what happens on the radio over time, for the Radio page's look back:

- **On the air:** when each of your stations was running and receiving, and which receiver wrote
  it, noted once a minute. A station that writes no text (listen only) is noted as such.
- **Receivers:** when a receiver was unplugged, held by another program, stalled or failed to
  start, and when it overloaded (1 % or more of its samples at the converter's limits in a
  30-second period), with the window it was looking at then; and each time it stepped its gain
  down by itself through its upconverter ([the gain](#medium-wave-and-shortwave)), one line per
  step, with the gain it went down to (in `radio events` and the API; not on the Radio page's map
  yet).
- **Seen:** what the receivers' watches saw and what a look around or a scan of a band found,
  on broadcast, amateur, utility and digital radio, and on private radio once you have confirmed
  you may listen to it: where, when, and whether it was wide, narrow or an AM carrier.
- **Said:** on private radio until then, only that something was said on a channel and when: from the
  receivers' watches and from band watches, never words, a voice or how strong it was.

Each thing is a span: what keeps happening at one place is one span that grows (a station seen
all day is one span; a busy channel's transmissions are one span with their count), noted in
memory and written once a minute. How long each is kept is the same as its kind of radio's text
([You decide what is kept](#you-decide-what-is-kept)), never longer than the store's own text
retention, and never longer than 30 days; a receiver's own events follow the store's retention, also at most 30 days.
Private radio is kept nowhere by default: it is shown from memory for as long as serve runs, and
is gone when serve stops. Switch keeping private radio on and it is written from then on; switch
it off again and what was written is removed at once. Digital radio, which gives no words, is
kept for digital's days: where and when it was seen, by default as long as broadcast stations.

`wavescribe radio events` prints it, band by band (`--hours`, 24 by default; `--json` for one
event per line); it reads the store, so private radio kept only in memory isn't in it.
`GET /api/v1/radio/events?hours=1` (or `24`, or `168` for a week; or `since` and `until`, in
seconds, at most a week apart) gives what happened, by band:

- `bands`: the bands where something happened, lowest first, each with `band`, `lo_hz`,
  `hi_hz`, `privacy`, `counts` (per kind) and `events`;
- `receivers`: each receiver's troubles (`kind` is `unplugged`, `busy`, `stalled` or `failed`,
  with `t_start`, `t_end` and `receiver`);
- `elsewhere`: what happened outside every band of your region;
- `memory_only`: the kinds of radio shown from this run only;
- `bucket_s` and `truncated`.

Every event has `kind`, `t_start`, `t_end`, `count`, `freq_hz`, `band` and `privacy`. By kind:
`writing` adds `station`, `receiver` and `listen_only`; `seen` adds `shape` (`wide`, `narrow`
or `am`) and `receiver` (none for a sweep); `said` adds `shape`; `overload` adds `receiver`,
`lo_hz`, `hi_hz` and `clipped`; `gain_lowered` adds `receiver`, `lo_hz`, `hi_hz` and `gain_db`;
`caught` (a band watch's catch) adds `id`, `station` and `voice`;
`alert` adds `id`, `station` and `severity`. Words are never in this answer: a catch's are read
with `/api/catches`, an alert's with `/api/alerts`. Catches and alerts on private radio come
only once you have confirmed you may listen to it and keep its words; digital radio has none. Over an hour every span comes as it is; over a day, spans of one kind at one
place less than 5 minutes apart come as one, with their counts added; over a week, less than an
hour apart. An answer has at most 2,000 events: past that the spans are joined further apart, up
to 6 hours, and then only the latest are given (`truncated`).

`ppm = 52` on a `[[device]]` corrects a dongle's crystal error (`rtl_test -p` measures it; a
whole number from -500 to 500); `--ppm` does the same for the `radio` commands and `?ppm=` in
an `sdr:` source ([COMMANDS.md](COMMANDS.md#wavescribe-listen) lists what such a source takes).
A `[[device]]` also takes `sample_rate` (2400000 by default: 240000, or a multiple of 240000
from 960000 to 3120000), which sets how wide a window the receiver hears.

The demodulators are Wavescribe's own (numpy and scipy, `dsp/`):

- **WFM** for broadcast FM: a channel about 200 kHz wide, de-emphasis, and the RDS decoder fed from the
  multiplex. A rule with `kind = "traffic"` alerts when a station's RDS starts a traffic
  announcement (ARCHITECTURE.md, *Alerts*).
- **NFM** for walkie-talkies, marine and amateur radio: a 12.5 or 25 kHz channel, de-emphasis,
  CTCSS tones removed, a noise squelch that opens when someone transmits whatever their level
  and shuts with the carrier.
- **AM** for aircraft: an envelope detector with automatic gain, and a carrier squelch. Medium
  wave and shortwave stations use it too ([Medium wave and shortwave](#medium-wave-and-shortwave)).

When a channel's squelch is closed the page shows "channel quiet" instead of silence.

### What each receiver is for

Each receiver has a role: it **looks around**, **writes stations**, or does **both**. Until you
choose, a receiver given stations of its own writes stations, and the others (or a lone
receiver) do both, so nothing changes until you set one. A role is a preference, not a wall:

- A look around takes the free receivers set to look around (or to both). When none of them is
  plugged in and free, it uses whatever receiver is free, and its line says so.
- A receiver set to look around can still be given a station.
- A plan of what to add ([Stations you can add from here](#stations-you-can-add-from-here))
  never moves a receiver set to look around.
- Changing a role stops and retunes nothing.

```sh
uv run wavescribe radio role b look       # receiver B looks around
uv run wavescribe radio role b default    # back to the default
```

The command asks the Wavescribe running in this home
([COMMANDS.md](COMMANDS.md#wavescribe-radio-role)); a program uses
`POST /api/v1/receivers/<id>/role` with `{"role": "look"}`, `"stations"`, `"both"`, or null
for the default. Each receiver in the lists gives `role`, `role_default`, `role_when_default`
(the role its default is) and `colour_order`, the order the page colours receivers in.

### Setting a receiver aside

To use a receiver with another program for a while (another SDR program, a decoder), set it
aside, and use it again when you are done:

```sh
uv run wavescribe radio set-aside a          # Wavescribe lets receiver A go
uv run wavescribe radio set-aside a --off    # use it again
```

The command asks the Wavescribe running in this home ([COMMANDS.md](COMMANDS.md#wavescribe-radio-set-aside)).
On the page it is **Set aside…** in the receiver's menu, beside its chip, which asks first, and
**Use it again** in its lane, its menu, its card under Selected or its row on a phone. Both send
`POST /api/v1/receivers/<id>/set-aside` with `{"on": true}`, or `{"on": false}` to use it
again: the page on the Wavescribe machine itself, the command with the control key, and any
other program with a `control` token.

Wavescribe then lets go of it and doesn't open it again until you use it again, a restart
included (it is saved as `set_aside = true` under `[device_overrides.<id>]` in
`config/ui.toml`; deleting the receiver forgets it). What ran there stops as it would on the
page, and rtl_sdr ends with it; only if something still holds the receiver after 5 s is rtl_sdr
ended by force (the log says so). What ran on it ends:

- its stations go to another receiver that hears them, or a free one is sent where it
  does, as for a receiver another program holds; failing that, they wait;
- a station pinned to it waits for it, and no other receiver covers it;
- a band watch on it stops, as any station there does;
- a look around hands the stretch it was sweeping to another receiver (`handed_on`) and goes on;
- the ear stops (`stopped`: `set_aside`);
- listening by hand, its spectrum monitor, a scan with it, a check of its setup and its
  waterfall end.

The answer is the receiver as `GET /api/v1/radio` lists it, and `stopped`: what it ended
there, of `look`, `hear`, `watch` (a band watch), `station`, `live` (listening by hand),
`monitor`, `scan` and `check`. In that list a receiver set aside has `state: "set_aside"` (null
otherwise) and no `trouble` or `busy_code`: it is neither busy nor unplugged
(`held_elsewhere` still names the program that has it, when macOS says). Each station waiting
for it says so (`waiting_why`: "Receiver B is set aside: Wavescribe isn't using it."). Look
around, Hear it, Hear whoever talks, listening by hand, a scan, a receiver's check and a move leave
it out, and refuse it with code `set_aside` when it is the one asked for or the only one that
would do;
`look_around.set_aside` lists the receivers a look skips for that; each refusal ends with "Use it
again first". Used again, it is a receiver like any other: what it was last told by the dongle
layer while it was set aside is forgotten, the stations another receiver covered come home to
it, and that receiver goes back where it was.

## Catching radio that only talks now and then

*Experimental.* Walkie-talkies, repeaters and aircraft are quiet most of the time, and when
someone speaks you rarely know on which channel. A **watch** listens to every channel of a band
at once and transcribes whatever is said on any of them, though weak, very short or overlapping
transmissions can be missed (see Limits, below). Each transmission is caught on its own, from its
first syllable, with the channel it was on.

On the page: select the band on Radio (click it on the scale) and press **Watch this band with
C** (the receiver it would use). Where listening to the band's kind of radio isn't confirmed
yet, it asks that first, once for the kind, and it says beforehand what that kind keeps. A receiver that hears the band keeps its
stations running beside the watch; one that doesn't is moved where it does, and if that leaves
stations out the page asks first, as when adding a station. A band wider than one receiver hears
is refused with a slice that fits, offered as a button. The band's view then says which receiver
watches it and what is kept, with **Read** and **Stop watching**, which frees it. What is caught
and kept is listed under **Caught**, a tab of Radio's panel (`#/radio/caught`; a section of the
list on a phone), by frequency, newest first: when, and the words, with **Hear it** where its
sound is kept and **Read this moment** where its words are in Read (in its station's column, or
Caught on the air). Give a frequency a name, tags and a note there, or **Add as a station**. **How
far back** narrows the list to the last hour, day or week, the band choice to one band (**All
bands** by default), and **With speech only** (ticked as Caught opens) to catches where someone
spoke. On a phone its first line is only "Speech your receivers wrote down, newest first.", and
its **?** opens the rest. Its first line names each kind it doesn't list now, and why, from the server's table
("Not walkie-talkies, business radio and unlisted frequencies, until you confirm you may keep
its words.": keeping their words at all, since by default nothing of them is kept; a kind that
keeps some days by default waits "until you choose keeping its words for longer"; and digital
radio's fact). Once that is confirmed while their words are still kept no days, the line says that setting is what closes it, and where to change it ("Its
words aren't kept now: set how long under What's kept.", What's kept a link to Settings, Storage
and privacy). A kind of radio that keeps nothing (walkie-talkies, by default) shows only in Read
while the watch runs, and Caught says so.

**Events**, beside **Signal** in the time row over the map (`#/radio/events`), is Caught's map: in place of the
receivers' lanes, one row for each band where something happened, at that band's height on the
scale, time running to "now" at the scale over the last **Hour**, **Day** or **Week** (Caught's own
How far back, which moves there). A dot is a catch Caught lists, under the same filters; a red
diamond is an alert from one of your stations. Dots that would sit on each other become one with their
count. Choosing a dot shows its catches in Caught; choosing a catch there by its time lights its
dot and its band's row. An alert opens a small card with **Open in Alerts** and **Read this
moment**. The scale still zooms and scrolls, and its light stays; the arrow keys move between
the dots. Where the server keeps a record of what happened (`GET /api/v1/radio/events`),
Events shows that too: something said where its words aren't kept (a grey dot: "Something was
said here: when, not what."), a signal
seen, one of your stations writing (a bar over its hours, with **Read from 14:02**, which opens its
column at the line nearest that moment), a receiver overloaded (with
**Open Health**), and each receiver's time unplugged or in trouble along the foot. On a phone the
rows come above Caught's list, each with a small timeline.
From a terminal:

```sh
uv run wavescribe radio watch a pmr446 --acknowledge     # all 16 PMR446 channels
uv run wavescribe radio watch a 2m --languages de en      # the 2 m band, German or English
uv run wavescribe radio watch a 446.0:446.1 --acknowledge --minutes 30   # a range in MHz
uv run wavescribe radio catches                           # what was caught and kept, with its words
uv run wavescribe radio note 446.00625 --name "Family" --tag home
```

`radio watch` prints a line for each transmission as it ends: when, the channel, how long and how
far above the noise it was, and whether anyone spoke in it. What was said comes underneath. In a
stations file, a watch is a station with `watch` in place of `mhz`:

```toml
[[station]]
id = "walkies"
name = "PMR446"
device = "a"             # tuned where it hears the whole band, or the watch can't run
watch = "pmr446"         # a band id from `radio bands`, or a range: [446.0, 446.1]
language = "auto"
languages = ["es-ES", "en"]   # optional: the languages it may be
acknowledge = true
# threshold_db = 8       # dB above a channel's noise that counts as a transmission, 3 to 40
```

A watch doesn't hold its receiver where it is. If the receiver is tuned where it doesn't hear
the whole window, from the stations file or because it was moved on the page later, Wavescribe
starts as usual and lists the watch as unavailable, with where to centre the receiver (as
`wavescribe serve` prints and `wavescribe doctor` warns). A move on the page that would leave a
watch out asks first, as for any station ([When the receiver has to move](#adding-a-frequency-as-a-station)).

How it works:

- Every channel has a noise floor of its own, learnt while it is quiet. A channel 8 dB above
  its floor for a tenth of a second is a transmission. A pause shorter than 1.2 s (a breath, the
  reply on the same channel) stays in the same catch.
- The receiver's last two seconds are kept, so each catch is demodulated from a moment before
  it was noticed: the first word isn't lost to the time it takes to notice.
- Whatever is always there (the dongle's spike at its centre, its own signals learnt with
  `radio spurs --learn`, a beacon) becomes part of the floor. A channel busy for two minutes
  ends as one catch and is then taken as noise.
- Noise rising on half the channels or more at once, with the receiver not overloaded, is
  interference, not traffic: nothing is caught while it lasts. If it stays for ten seconds (a charger switched on nearby), it is taken
  as the new floor. The station's status says the watch is deaf while it lasts, and
  `radio watch` prints a line when that starts and when it ends.
- Unless one channel stands 15 dB or more over all the others beyond its neighbours: that is a
  transmitter close by overloading the receiver, and the rest of the window rising is what it
  does to the receiver. That channel is caught and marked as overloaded, and nothing else is
  caught while it lasts (see [Testing with a walkie-talkie](#testing-with-a-walkie-talkie)).
- A transmitter close by on none of the band's channels (on another frequency the receiver
  hears, or at its centre) is said, not caught: the channels hear only its products, and the
  strongest of them is no transmission. The status says where it was, when that is clear.
- The receiver's converter clipping (1% of its samples or more at their limits) with no channel
  standing out is an overload too, not interference, though there is nothing to catch: a
  transmitter on none of the channels, or beyond what the receiver hears. It is said the same
  way, with no frequency. Lasting ten seconds, it is taken as the new floor, as interference is,
  so the watch hears again; the overload stays noted while the receiver clips.
- Up to four transmissions are demodulated at once. Transmissions on different channels at the
  same moment are transcribed one after the other, never mixed.

**Language `auto`** (the default for `radio watch`, and a choice for any station whose language
you don't know) lets Whisper tell the language of each utterance: not everyone on a band speaks
the same one. `languages` narrows the choice to the
ones you expect, which helps with short and noisy utterances. Speech clearly in none of them is
still taken as the language heard, because told the wrong language Whisper translates instead of
transcribing. Language `auto` needs a Whisper model (`uv run wavescribe models fetch
whisper-large-v3-turbo`). A watch with one language works with any model. Below 30 MHz (medium
wave and shortwave) noise is loud between voices, and `radio tune` and each band's
`auto_note` there say so where the language is chosen: "With the language left to be detected, noise
can come out as words that weren't said." With no language given and no default one (the one
said to be on the air at the first run), adding or tuning a station asks which one (code
`language`).

**What is kept.** A watch takes the strictest class of any channel in its window (private radio
over digital, though digital comes after it in the list of kinds), with the same confirmation.
Its catches are kept as long as text of that class, with the words heard in each
and their translations, and leave this machine only where that class's text may: `/feed/v1/catches`
([FEED.md](FEED.md)) and the `list_catches` operation (`GET /api/v1/radio/catches`, through the
agent tools' `call_operation`: [AGENT_TOOLS.md](AGENT_TOOLS.md)) give no others. With the defaults,
a PMR446 watch keeps nothing: its catches and words are shown while `radio watch` runs and never
written down, so `radio catches` stays empty. A 2 m watch keeps both for 7 days, on this machine
only. Notes on frequencies (`radio note`) stay on this machine and are its heard list's names too.

**Reading it.** In Read a watch is a station: a row in the list with its own column, each
stretch of talk headed by the channel it was heard on (*446.03125 MHz · Walkie-talkies, channel
3*), live as it is caught and, for a kind of radio that keeps text, after a reload too. What a
watch that isn't kept caught (one run with `radio watch`, or one deleted since) is read in
**Caught on the air**: one column for all of it, each stretch with its frequency and band, its
row in the list once something is in it. It holds what `kind_rules` offers for `caught`: open
radio (broadcast, amateur and utility), and private radio once its `keep_more` is confirmed and
its text is kept (confirmed but kept no days, its `setting` says "Its words aren't kept now: set
how long under What's kept."); digital radio never, since it gives no words. While empty, it says which. Caught on the air stays on this machine, since
what no configured station heard doesn't leave it (the page on a phone or another computer, and
the feed, don't show it). A time in it plays the moment where its kind of radio keeps audio.

**Alerts.** Alert rules read a watch's words like any station's. A silence alert
(`kind = "silence"`) on a watch goes off only when the receiver stops sending: a quiet band is
what a watch hears most of the time.

Limits:

- **A watch covers what one receiver hears at once**, about 2.2 MHz (2.25 MHz from the first
  channel to the last, at 2.4 MS/s). A wider band is refused with a slice that fits: the one with the most
  of the band's own channels, so marine VHF's slice is the ships' channels, not the business and
  public-service radio in its middle. The refusal also says which parts of the band are another kind of radio:
  a watch is kept as the strictest kind in it.
- **NFM and AM only**: no broadcast FM, which talks all the time anyway.
- **Up to four transmissions at once.** A fifth while four are running isn't caught; the log
  (`data/logs`) counts it as `watch_missed`, without its frequency for a class that keeps
  nothing.
- **Shorter than 0.3 s isn't kept** (data bursts, key clicks).
- **A weak signal next to a strong one can be missed:** a channel 20 dB weaker than a busy one
  within three channels is taken for that signal's splatter. The receiver also shows a weaker
  mirror of strong signals about its centre, which the watch ignores, so a channel 20 dB weaker
  than the one opposite it about the centre is missed too.
- **In a window centred between two channels** (a band wider than about 0.9 MHz), the two
  channels next to the centre lie close to the dongle's spike and are the least sensitive.
- **Started from a terminal (`radio watch`), a receiver that sends nothing when the watch starts
  ends it with an error.** Once it has sent data, a receiver that drops out and comes back (an
  unplugged or reset dongle) is picked up again by itself, as under `serve`, and at the end the command says how long it
  wasn't heard and exits with status 1.
- **Busy bands queue up.** Catches go through speech recognition one after another, so on a band
  with many transmissions their words come later. Beyond 16 waiting, more are counted in the log
  (`watch_behind`) and not kept.
- **While a transmitter close by overloads the receiver, only its channel is caught.** A weaker
  transmission elsewhere in the window at the same moment is missed; one already being caught
  goes on, marked as overloaded too. Two transmitters that close at once, a few dB apart, leave
  no channel on top, and the watch is deaf while they last: an overload with no frequency, said
  after 3 s, and not said to be off the channels. A single
  strong carrier that comes with noise across the window looks the same as a transmitter close
  by, and is caught as one, or said as one if it is on none of the channels.
- **One overload is one transmitter.** Its channel is fixed when the watch is first sure of it, and
  a second transmitter close by, keyed on another channel before the first one's overload is over
  (half a second after it), isn't caught. Replies on the same channel are.
- **A transmitter close by on none of the band's channels is said, not caught**, even where it
  is a transmission someone meant to send (a handheld on a frequency next to the band). One that
  stays on for ten seconds is taken as the new floor, as interference is, and the watch hears
  through it.
- **Tried on the air only briefly**, with an indoor whip on 2 m, where short transmissions on an
  amateur channel were caught and logged; also on synthetic signals and with no antenna (no
  false catches in 10 minutes on PMR446 and on 2 m). How the watch handles a transmitter close by,
  on a channel or on none of them, is tried on synthetic signals only. Speech from a
  walkie-talkie at a sensible distance hasn't been tried.

### Testing with a walkie-talkie

A walkie-talkie keyed in the same room as the antenna is far stronger than anything the receiver is
meant to hear, even at its lowest power. It overloads the receiver: the waterfall lights up across
the whole window, the receiver's Details in **Radio → My setup** mark it *overload*, and copies of
the signal show on other channels. That is the receiver overloading, not the walkie-talkie's own
emissions: the same radio a few rooms away shows as one channel. To test a watch:

- transmit only with a radio you may use on that band: on PMR446 that is a licence-free PMR446
  set (low power, fixed antenna), not a general handheld tuned to its channels; on amateur bands,
  a licence;
- keep the walkie-talkie a few metres from the antenna or more (another room is better), never
  touching the antenna or its cable;
- use its low-power setting, if it has one;
- talk for a few seconds, then look under **Caught** on Radio (or in Read, for a kind of radio
  that keeps nothing).

If the receiver is overloaded anyway, the watch still catches the transmission on its channel
and marks it as overloaded (`overload`), but its words may be missing: an overloaded receiver
distorts what it hears. The watch's status says "A very strong signal nearby
overloaded Receiver A. Move the radio further away, or lower the gain in Radio → My setup, under
the receiver's Details.",
and the log has `watch_deaf` with `reason=overload` for an overload of 3 s or more (noise is
`reason=interference`). `radio watch` prints the same sentence in the terminal, with `--gain` for
the gain. A station's column in Read says *RF overload: lower the gain* while its receiver
clips. Distance helps more than gain: a walkie-talkie in the same room can overload the
receiver even at a low gain, and a lower gain makes weak, distant transmissions harder to catch.

A radio keyed close by on none of the band's channels (tuned elsewhere in the window, or near
the receiver's centre) overloads the receiver the same way, but there is nothing to catch: the
channels hear only its products. The watch catches nothing, and the sentence says where it was,
for example "It was at about 445.906 MHz, not on one of the channels of PMR446 walkie-talkies
(446.00625 to 446.19375 MHz), so nothing was caught.", before what to do. Where the frequency
isn't clear (at the very edges of what the receiver hears, or with the receiver clipping on a
signal it can't see) it says "It wasn't on one of the channels of …". With no catch to carry
it, this is said at once, however short the key-up: in the status, in the log (`watch_deaf`
with `reason=overload` and `on_channel=false`, then `watch_hearing`) and by `radio watch`. A
key-up that lasts is taken as the new floor after ten seconds, and the watch hears again
(`watch_hearing` with `learnt=true`); the status keeps the overload while the receiver clips.

## What Wavescribe does with each kind of radio

The band plan puts every frequency in a class, and the class decides what happens to what is
heard there: in the store, the feed, webhooks, remote followers and alerts. These are the
defaults:

| Class | Examples | Asks before you listen | Text kept | Audio kept | Text leaves this machine | Alerts leave this machine |
|---|---|---|---|---|---|---|
| broadcast | FM, medium wave, weather radio | no | like any station | yes | yes | yes, with the words |
| amateur | 2 m, 70 cm | no | 7 days | no | no | yes, without the words |
| utility | airband, marine VHF | yes | 3 days | no | no | no |
| private | PMR446, FRS, CB, 433 MHz, business and public-service radio on VHF (157.45-160.6 MHz, between the marine channels), anything no plan lists | yes | never (shown live only) | no | no | no |
| digital | DAB, DVB-T, digital emergency networks, mobile networks, ADS-B, satellite navigation | no: nothing decodes it | no words; where and when it was found: like broadcast stations | no | no | no |

- **Leaves this machine**, in both columns, means the `/feed/v1` API, webhooks and live
  pushes, a mesh output, the page on other devices, digests for other machines, and other
  Wavescribe nodes following this one. A transcript that leaves carries its class, and the machine that receives it applies
  its own rules for that class.
- **Where an alert was heard decides what of it leaves:**
  - On broadcast: the whole alert, with the words.
  - On amateur radio: the rule that matched, the time and the station, without the words, the
    matched terms or the audio. The words go too once you let amateur text leave.
  - Only on aircraft and ship radio, walkie-talkies or digital radio: nothing, not even that a
    rule matched, until you confirm you may send that kind out. After that the alert leaves
    without its words, and with them once you also let that kind's text leave. On a station
    another Wavescribe gives you, classed digital, whose sender said nothing of its kind or
    said digital, what an earlier version kept counts as private radio; an alert raised on it
    now is digital radio's.
  - On one of those kinds and on broadcast or amateur radio at the same time: the alert leaves
    without its words, as heard on the broadcast or amateur stations only. The other stations
    and their kind aren't named.
  - An alert heard on several stations carries its words only if every one of them may send
    its text out.
- **An alert's words** are saved only where that kind's transcript is kept, and for as long.
  For private radio, which keeps no transcript by default, the alert says that a rule matched
  and not what was said. There is no separate setting for this.
- **Never (shown live only)**: the page shows the words as they are heard, and nothing is
  saved. For private radio that includes the frequency and time at which it was found
  ([What is found of private radio](#what-is-found-of-private-radio)).
- **Finding a signal doesn't record what it says.** A look around, a scan and the receivers'
  marks note where signals are (frequency, width and strength) in every band they cover,
  including bands whose content isn't kept, such as private radio by default, and digital radio,
  which Wavescribe can't read at all. These finds follow the rules of their class
  ([You decide what is kept](#you-decide-what-is-kept)) and never hold what was said: an FM find keeps only what the station sends about itself
  (its RDS name, programme type and radiotext).
- **Digital signals aren't decoded.** Wavescribe has no digital decoder, for public services
  (DAB, DVB-T, ADS-B) or any other, so a digital signal gives no words, and what you hear of it
  is noise. It is a find like any other: the frequency and time at which it was seen are kept,
  by default as long as broadcast stations' transcripts, and you can name it. Hear it plays one
  as an ordinary radio would, asking nothing, with "Digital radio: it will sound like noise;
  Wavescribe has no decoder for it." beside the button: a band plan can be wrong where you are.
  Radio never offers to add, watch or keep one, and Hear whoever talks skips one and counts it.
- Wavescribe's receivers only receive: it has no code that transmits with them. A mesh output
  is separate from them. It hands an alert to a Meshtastic® node, and the node sends it
  ([FEED.md](FEED.md#push-outputs)).

### What Wavescribe asks you, once per kind

Wavescribe asks at the moment you do something, once for each kind of radio, and you confirm
one sentence. Nothing is asked ahead of need and nothing is ticked for you:

| When | Which kinds | You confirm |
|---|---|---|
| you first listen to it: hear it, tune it, add it, watch it | aircraft and ship radio (utility), walkie-talkies, business radio and unlisted frequencies (private) | "Some countries restrict this, so Wavescribe asks: I confirm I may listen to aircraft and ship radio where I am and keep its transcript on this Mac for 3 days, and I take responsibility for it." (Private radio keeps nothing by default, so its sentence leaves out the part about keeping its transcript.) |
| you keep its words longer than its default (3 days for aircraft and ship radio; any days for private radio, which keeps nothing by default), or its sound | amateur radio (its sound only: its words are kept 7 days, and longer asks nothing), utility, private | "Some countries restrict this, so Wavescribe asks: I confirm I may keep more of aircraft and ship radio on this Mac (its words for longer, its sound), and I take responsibility for it." |
| you let it leave this Mac: the feed, webhooks, a mesh output, followers, the assistant's model online | every kind but broadcast | "Some countries restrict this, so Wavescribe asks: I confirm I may let what Wavescribe hears on aircraft and ship radio leave this Mac, to the people and programs I send it to, and I take responsibility for it." |

The table quotes the sentences for aircraft and ship radio. Each kind has its own, naming it:
radio amateurs, aircraft and ship radio, walkie-talkies, business radio and unlisted
frequencies, or digital radio. Digital radio gives no words, so its sentence is about letting
the frequencies and times at which it was found leave this Mac.

- Looking around, sweeping a band and tuning a digital frequency ask nothing. A sweep finds
  where signals are, never what they carry, and digital radio is never decoded. The short listen
  to a find that follows runs only on kinds you may already listen to
  ([Listening for a moment](#listening-for-a-moment)).
- Once a kind is confirmed for listening, every station and frequency of that kind runs without
  asking again. A station that moves into a kind you haven't confirmed (another frequency,
  another region) asks then.
- A change to what is kept or what leaves (below) that needs a confirmation is refused until you
  give it, and nothing changes. The refusal has the code `unconfirmed`, the `act` (`keep_more`
  or `send_out`), the sentence (`says`) and the call that confirms it (`confirm`).
- On the command line, `wavescribe radio confirm utility listen` gives a confirmation to the
  Wavescribe running in this home (also `keep-more` and `send-out`), and `--acknowledge` on
  `radio tune` or `radio watch` confirms listening to the kind it tunes. A program reads them
  with `GET /api/v1/radio/confirmations`:
  - `kinds`: each kind with its `name`, its `acts` (each with `at` and `by`, or null) and `says`;
  - `waiting`: what waits for an answer (see *After an upgrade* below);
  - `kind_names`: every kind, broadcast included, with its `label`, its `name` as it reads in a
    sentence, and its `words`, as `/api/state` gives them too.

  `POST /api/v1/radio/confirmations/<kind>/<act>` gives one. Its `given` is true when this call
  gave it, and false when it had been given already.
- **Taking a confirmation back** is as easy as giving it:
  - On Radio, a band's guide says when listening to its kind is confirmed, with **Take it
    back**, and then says what that stopped.
  - In Settings → **Storage and privacy** → *What's kept of each kind of radio*, each
    confirmation is a line under its kind: what it allows, who gave it and when, with **Take
    back** and what taking it back does. Taking back keeping more deletes, so it asks for a
    second press.
  - `wavescribe radio confirm utility listen --withdraw`, or
    `DELETE /api/v1/radio/confirmations/<kind>/<act>`.

  The answer says what stopped (`stopped`). For `listen`, that is the stations of that kind,
  which stay listed and switched off until you confirm again, and Hear it or the hand tuner if
  they were playing it. For `keep_more`, it is what will be deleted within a minute (`removes`,
  below) and how many days the kind's transcripts are kept from now on (`text_days`). For
  `send_out`, nothing of that kind leaves this Mac any more, its alerts included (amateur
  radio's still leave without their words, as they do by default), and none of it goes to the
  assistant's model online. Taking back listening or sending out deletes nothing.
- **What taking one back does** is shown beside each confirmation before you take it back. The
  API gives that sentence as `taking_back`, and the number in it as `taking_back_count`.
  - Listening: the kind's stations and band watches stay listed but switched off, and Hear it
    and the hand tuner stop playing it until you confirm again. Private radio's marks go quiet
    on the dial. Nothing is deleted.
  - Keeping more: within a minute, Wavescribe deletes what this confirmation let it keep. That
    is everything of the kind older than its default number of days, and all of its sound,
    whatever its age. For private radio, which keeps nothing by default, that is all of it. For
    amateur radio it is only the sound, since keeping its transcripts longer never needed a
    confirmation. What goes: transcript lines with their translations, transmissions caught on
    it, the frequency and time of its finds, and the words of its alerts (the record that each
    alert was raised stays). With nothing to delete it says "Removes nothing: none of it is kept
    beyond the default now." To keep less without taking the confirmation back, change **Kept
    for** or **Audio kept** under *What's kept* instead: a shorter time deletes only what is
    older than it.
  - Sending out: what is heard on that kind stops leaving this Mac, its alerts included
    (amateur radio's still leave without their words, as they do by default), and the
    assistant's model online stops reading it. For digital radio, the frequency and time of
    its finds stop leaving. Nothing is deleted, and what has already left can't be called back.
  - A confirmation given in the stations file says "Confirmed in the stations file: take it out
    of that file to take it back."
- In the stations file, `[radio.confirmed]` confirms for you as the file's author
  (`utility = ["listen"]`), and only editing the file takes those back (code `in_file`). A
  station's own `acknowledge = true` holds for that station, for the kind its frequency is in
  when the file is read. Write the kind instead (`acknowledge = "utility"`) to be asked again if
  that ever changes.
- **After an upgrade from an earlier version**, each kind you had confirmed on a station or for
  looking around counts as confirmed for listening, and nothing else is assumed. Transcripts you
  kept longer than the default, on the page or in the stations file's `[radio.policy]`, are
  never deleted by the upgrade, nor by `wavescribe listen` run before `serve` has carried them
  over. They wait for your answer, and the log, the page and the API say so in one line, such as
  "You keep aircraft and ship radio for 30 days: confirm you may, or it goes back to 3 days." On
  the page that line is in Settings → **Health**, under *Waiting for your answer*, and under the
  kind in *What's kept*, each with **Confirm…** and, where it applies, **Back to** the kind's
  default. In the API it is `radio_waiting` in `GET /api/v1/health`. Confirm keeping more, or
  set the days back. Until you confirm, no sound of that kind is kept and nothing of it leaves
  this Mac ("Aircraft and ship radio no longer leaves this Mac until you confirm you may pass it
  on.").

### You decide what is kept

The defaults are cautious, and you can change every one: on the page (Settings → **Storage and
privacy** → *What's kept of each kind of radio*), or in the stations file. Some changes ask once
for the kind (above): keeping a kind's transcripts longer than its default (amateur radio never
asks for this), keeping its sound, and letting a kind other than broadcast leave this Mac. On the
page the sentence appears under the change, unticked. Ticking it confirms and makes the change;
leaving it unticked changes nothing.

```toml
[radio.policy.amateur]
text_days = 30          # a number of days, "keep" (as long as the general retention) or "never"
audio = true            # keep the audio of what was said (asks: keep more)
export = false          # let the text leave this machine (feed, webhooks, followers; asks: send out)
online = false          # its words may go to the assistant's model online (asks: send out)

[radio.confirmed]
amateur = ["keep_more"] # confirmed by the file's author (listen, keep_more, send_out)
```

`text_days = "never"` keeps no transcript of that kind: its words are only shown live. It
replaces the old `0`, which still works in older files. The general retention for broadcast
stations is a separate setting, where text with no age limit is `"keep"`: `serve --text-days
keep`, or **No age limit** under *How long it's kept* on the page.

An earlier version's `quote_in_alerts` key is ignored, and the log says so once: alerts carry
the words wherever the kind's transcripts are kept.

Digital radio gives no words, so its `text_days` say how long the frequency and time of each
find are kept: by default as long as broadcast stations' transcripts, and with `"never"` nothing
is saved (finds are shown for this run only). Keeping it longer asks nothing, since there is
nothing more of it to keep. Letting its finds leave this Mac asks.

`wavescribe radio kept` shows and changes the same settings from a terminal
([COMMANDS.md](COMMANDS.md#wavescribe-radio-kept)).

`online` matters only when you run the assistant online
([MODELS.md](MODELS.md#run-a-job-somewhere-else)). Broadcast may always go there. Any other kind
goes only when you turn `online` on for it and have confirmed that kind may leave this Mac. Turn
it on only for radio you may pass on to that service: in many countries passing on other
people's conversations is against the law.

Changes on the page are laid over the file's settings and apply at once, also to what is
already kept: within a minute, a shorter time deletes older transcripts and the words kept in
alerts, even while nothing is being received.

These rules are about content: words and audio. Where signals are is kept apart from it, never
with what was said, and follows its kind: broadcast finds may be read from other devices like
broadcast text, other kinds' once you let that kind leave, private radio's never by default. A look around or a scan records each signal it finds (frequency,
width and strength) in the heard list, until you forget it (`DELETE /api/v1/radio/heard`), and
in the last 20 saved scans. Private radio is the exception (below). A receiver's mark is kept as
long as its class keeps transcripts, so by default private marks are forgotten when serve stops,
and digital ones last for digital radio's days
([What the receivers saw](#catching-radio-that-only-talks-now-and-then)). A shorter time, or
`"never"`, deletes them from the store within a minute. Digital radio is in the heard list too:
where and when it was found, and the name you give it.

### What is found of private radio

Where and when a walkie-talkie, a CB radio or anything no band plan names was heard can show
when your neighbours talk, so it follows what you keep of private radio's transcripts. By
default (*Never: shown live only*) it lives in memory only and is gone when Wavescribe stops:

- A scan, a look around and the receivers' marks show it like anything else: on the dial, under
  *What's here*, in the last scan's spectrum, and as a mark that says only "seen" until you
  confirm you may listen to it. Once you confirm that, you can hear it, add it as a station and
  watch its band ([Your own walkie-talkies](#your-own-walkie-talkies)).
- None of it is saved. It isn't in the heard list (`data/radio/heard.json`) or in the store
  (marks, catches). The saved scans (`data/radio/scans/`) leave its signals out and show a flat
  spectrum where private radio is, so a scan of walkie-talkie channels alone saves no file. The
  log says that the hand tuner or *Hear it* is on private radio, never on which frequency.
  `radio heard` lists only what is saved.
- After a restart it isn't there until it is found again.

If you keep private transcripts for some days instead (this asks once: keep more), its finds are
saved too, and deleted when those days are up, counted from when each was last heard. Set it
back to *Never* and they leave the disk at once (the store's marks and catches within a minute),
and stay on the page until Wavescribe stops. Private finds that an earlier version of
Wavescribe saved are deleted when Wavescribe starts, unless you keep private radio. A note you
write about a frequency (`radio note`) is yours and stays, and a name you give a private find
under *What's here* stays with the find.

## The law where you are

Laws on receiving radio differ by country, and **you are responsible for following yours**.
Wavescribe can't know where you are or what you may do there, so it leaves those decisions to
you and asks for them when they come up. This section is about radio itself; the
[terms of use](TERMS.md) cover the rest, such as copyright, other people's privacy and
liability. What the law restricts depends on the kind of radio and on what you do with it:

- broadcast radio is meant for the public; what you keep of it, and stations' streams, are
  covered in the [terms of use](TERMS.md#using-it-lawfully-where-you-are);
- amateur radio may usually be listened to, though using or passing on what is heard can be
  restricted;
- other radio (walkie-talkies, business radio, aviation and maritime traffic) isn't meant for
  the public: in some countries even listening to it is against the law, and in others
  recording it, using what was said or passing it on is;
- in some countries even telling someone that a message was received counts as passing it on,
  so an alert from such radio can count too, even without its words;
- in a few countries even scanning for such radio can count;
- in a few places owning or using a receiver needs a licence or a permit, in a vehicle for
  example.

Wavescribe's defaults are cautious, but they aren't the strictest reading of every country's
law. Out of the box it asks before it listens to aircraft and ship radio, walkie-talkies, business radio and
unlisted frequencies,
shows walkie-talkie and unlisted channels live only, keeps aircraft and ship transcripts for 3
days and amateur transcripts for 7, keeps no audio of any of them and sends none of their words
off this Mac. Alerts heard on aircraft and ship radio, walkie-talkies and digital radio stay on
this Mac until you confirm you may send that kind out; an amateur alert leaves without its words
([above](#what-wavescribe-does-with-each-kind-of-radio)). What an earlier version kept of a
station another Wavescribe gives you, classed digital, whose sender said nothing of its kind or
said digital, counts as private radio; an alert raised on it now is digital radio's.

- Where you may not listen to a kind of radio, don't confirm it.
- Where you may listen but not keep a transcript, set `text_days = "never"` for that kind before
  you tune it: its words are then only shown live.
- Where what is said may not be transcribed at all, add the station as **Sound only**
  ([Listen only, transcribe, or translate](#listen-only-transcribe-or-translate)), or don't tune
  it.

You can change all of this (above), within what the law where you are allows. If you're unsure,
ask your national radio regulator. Nothing here is legal advice.

## Band plans and regions

`src/wavescribe/radio/bands.toml` lists the bands, each with its edges, regions, demodulation,
channel raster or channel list, and class. Where a region demodulates a band differently, the
band says so: CB is narrowband FM in the CEPT countries and AM elsewhere. Regions follow the ITU:

| Region | Where |
|---|---|
| `cept` | Europe (CEPT countries): Region 1 plus European-only bands such as PMR446 |
| `1` | Africa, the Middle East, the rest of Region 1 |
| `2` | The Americas |
| `3` | Asia-Pacific |
| `jp` | Japan (its own FM band) |

Until you choose a region, the band list follows the country of this Mac's time zone, else that
of its region setting (the time zone says where the Mac is; the region setting stays after a
move), but each frequency takes the strictest class any region gives it (FM broadcast excepted):
a Mac set to US English may well be in Europe, where 446 MHz is walkie-talkies rather than
amateur radio. Set your region with `[radio] region = "2"` in the stations file, or on the page (**Radio → My
setup** → **Where you are** → **Band plan**). Look around's *Where shall I look?* ends
with *Where you are* and the band plan its bands come from, and where it came from when it
wasn't chosen on the page; its **Change it in My setup** leads to that setting. Where a region
has its own version of a band, the usual name finds it: `airband` is the Americas' `airband-25`
(a 25 kHz raster), `fm` their `fm-americas`, `2m` their `2m-wide`. To add a band,
add a `[[band]]` to `bands.toml`: it's data, not code. A frequency that no plan for your region
lists counts as private. One that any region marks as digital counts as digital everywhere. A
channel is as wide as its station's `channel_khz`, or else its band's channels (200 kHz for
FM, 25 kHz where no plan says); one whose edge reaches a stricter band takes that band's class:
a channel just below 380 MHz, where digital services start, counts as digital.

Changing the region never makes a station less strict by itself. If the new region puts a
station's frequency in a class that keeps more (446 MHz is walkie-talkies in Europe and amateur
radio in the Americas), the station keeps its old class until you confirm that you may receive
it as the new one: in the note on the station's card, or with
`POST /api/v1/stations/{id}/confirm` and `follow_region` ([API.md](API.md)).

What was found follows the new region at once: the marks, the list of what scans heard and the
saved scans. A find whose place it puts in a stricter kind (80 MHz is broadcast FM in Japan and
private radio in Europe) is that kind from then on: shown only where that kind may be given,
kept as that kind's finds are (private radio's, by default, not at all), and listened to for a
moment only once you have confirmed that kind. A saved scan's spectrum goes flat where the new
region's plan has private radio, as it does for any scan while private radio isn't kept. A find
the new region would put in a less strict kind keeps the kind it has, and a private find stays
private where the new region's plan says digital, since digital radio's finds are kept and shown
as open radio's are.

The change says what it did to what was found, as you make it: "2 finds now count as private
radio; where they were heard is no longer kept." It counts places as Found lists them, so one
place found by a mark and by a scan counts once. Unless you keep private radio's finds, those
finds leave the marks, the list of what scans heard and the saved scans on disk at once. The
ones Wavescribe has already read since it started stay in view until it stops, as any find of
a kind not kept does; marks it hadn't read yet are gone at once. Choosing a country does the
same.

## Why there is no downloaded station list

Wavescribe can't ship a list of every station in the world. National frequency registers are
often published under terms that forbid redistribution or derived works. Community lists are
usually for private use only, and open data covers very few stations with their frequencies.
What Radio shows as heard here (the marks, a band's *What's here*) is therefore built only from
what your own receivers heard, in scans, looks around and as they run: it describes what *you*
can receive, and needs no data from outside.

## What an FM station sends about itself (RDS)

An FM station heard on a radio receiver usually sends a few facts about itself beside its sound
(RDS). Wavescribe reads them for each running FM station, on the hand tuner and in scans:

| Field | What it is | Reported once |
|---|---|---|
| `pi` | programme identification, 4 hex digits: the same on every frequency of a programme | two groups running agree |
| `ps` | the station's name, up to 8 characters | the same complete name twice, or each of its pieces voted twice |
| `pty`, `pty_name` | programme type, 0 to 31, named from the European table | the most frequent, seen at least twice |
| `ptyn` | programme type name: the station's own word for what is on | each half twice running |
| `tp`, `ta` | the station carries traffic announcements; one is on now | two groups running agree |
| `ms` | `music` or `speech`, as the station flags what it sends now | two groups running agree |
| `stereo` | the station flags its sound as stereo | two of the groups that carry it agree |
| `rt` | radiotext: what's on, a headline, up to 64 characters | each piece twice running, the whole text held |
| `rt_plus` | RadioText Plus: parts of the radiotext by what they are, such as `item.title`, `item.artist`, `programme.now` | its announcement seen twice, the same tags twice running, on a radiotext held whole |
| `af` | other frequencies with the same programme, MHz | each seen twice |
| `ecc` | extended country code: with the PI's first digit, the country | the most frequent, seen at least twice |
| `ct`, `ct_offset_min` | the station's clock, UTC to the minute, and its local offset in minutes | two clock groups that agree with each other and with the time between them |

A group counts only for a station whose PI has repeated, so noise on an empty channel never
names or describes one. `seen` says, for each field, when it was last confirmed.

The name, radiotext, programme type name and RadioText Plus are the station's own text: anyone
on the air can send any words there. The clock is the station's claim, and nothing is set from
it.

**On the page.** A running FM station's column on Read, and Radio's panel for a broadcast
frequency that is kept or being heard, show what it sends, only what it sends: what is on (from
RadioText Plus, "Now: title · artist", else its radiotext), *Traffic announcement now* while it
flags one, and its programme type (its own word for it where it sends one). *More from the
station* folds away its other frequencies ("Also on 98.1, 101.3 MHz") and its clock ("The
station's own clock says 14:02", only while it was confirmed in the last five minutes). All of
it is shown as text, never as a link. The first time a device shows any of it, one line says
what it is, with the way here.

**From a program.** `GET /api/v1/rds` gives each running FM station's RDS, and
`GET /api/v1/stations/{id}/rds` one station's ([API.md](API.md#routes)).
`GET /api/v1/rds/changes` gives what changed (a new name, programme type, traffic announcement,
radiotext), kept in memory, the last 2,000 changes of all stations, until Wavescribe stops. A
field counts once the station's decoder has confirmed it, so a decoder starting again after a
retune records nothing until it has; the clock isn't followed. Live, the same changes come as
`rds` events (`/api/v1/events?events=rds`, `/feed/v1/events?events=rds` and
`wavescribe follow --rds`). `/feed/v1/stations`, `wavescribe stations --json` and the agent
tools' `stations` give each station's `rds`, null for one that sends none. A program reads it as
it reads what was heard ([API.md](API.md#what-a-token-sees)).

## Known limits

Corrections and pull requests on any of these are welcome.

- **Narrowband FM and AM are experimental**, and so are several dongles sharing one antenna
  through a splitter. Broadcast FM with RDS is the part that has run on air longest.
- **Narrowband FM is set up for 12.5 kHz channels** (PMR446, most European repeaters). Wider
  signals (±5 kHz deviation: marine, NOAA weather, GMRS, amateur FM in the Americas) come out
  twice as loud and distorted in a 12.5 kHz channel (29–41 dB SINAD against 48–63 dB with
  `channel_khz = 25`, on synthetic signals). The band plan gives the amateur bands of Regions 2
  and 3 and marine VHF 25 kHz channels on Radio; for a station in the
  stations file, set `channel_khz = 25`.
- **Frequency correction is manual.** An ordinary 50 ppm dongle is about 22 kHz off at 446 MHz:
  measure it with `rtl_test -p` and set `ppm`. A dongle with a TCXO (RTL-SDR Blog V3 or V4)
  needs none.
- **Programme type names follow the European RDS table.** North American stations (RBDS) number
  them differently, so their type can be named wrongly; `pty`, the number, is always given.
- **RDS: EON and the programme item number aren't read** (what a station says about other
  networks, and when the programme on now was planned to start).
- **No SSB or CW**, so amateur radio means FM repeaters and simplex, and below 30 MHz only AM
  broadcast and CB (NFM in Europe, AM elsewhere) are heard as words. No DAB, HD Radio, DMR,
  TETRA or other digital voice.
- **Speech recognition on aircraft and handheld radio audio is likely poor:** the models were
  trained on cleaner speech.
- **About 2.2 MHz per receiver.** A dongle takes in 2.4 MHz at a time (2.4 million samples a
  second) and its filter fades the edges, so Wavescribe follows stations in the middle of it:
  broadcast FM up to 1.08 MHz either side of the receiver's centre (2.16 MHz), narrow channels
  up to 1.14 MHz (2.28 MHz; a watch, 2.25 MHz from its first channel to its last). Stations
  further apart need another receiver.
- **0.5-1766 MHz with an RTL-SDR Blog V4 or V4L, 24-1766 MHz with other dongles** (other
  tuners: [Tuners and antennas](#tuners-and-antennas)). Long wave isn't reached, and the V3's
  direct sampling and outside upconverters aren't supported yet
  ([Medium wave and shortwave](#medium-wave-and-shortwave)).
- RDS needs a stronger signal than audio does. A whip antenna indoors names the strongest
  stations only; an outdoor antenna names most of them.
- Scans are a snapshot. Watch for a few minutes, and scan at different times of day.
