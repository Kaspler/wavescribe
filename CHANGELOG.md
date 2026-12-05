# Changelog

What changed in Wavescribe, newest first, by theme. The guides say how each part works now.

## Unreleased

### A radio of your own *(experimental)*

- A station can hear one of the computer's sound inputs: a radio plugged in by cable, or one
  held to the microphone. `inputs` lists them, `inputs test` listens for 10 seconds and says
  how loud it is (nothing is coming in, very quiet, good, too loud), and `stations add --input`
  adds one; the API has the same (`GET /api/v1/inputs`, `POST /api/v1/inputs/{id}/test`, and
  `input` on a station).
- In the Mac app, the app asks macOS's question about the microphone itself, when the sound
  is tested or a station on an input first starts, and comes to the front for it. Run as the
  background service, which can't show the question, a station on an input records nothing
  until it is answered and says so, and a test of the sound is refused with the same words:
  run Wavescribe from the app rather than as a service, and answer the question there. Not yet
  checked on a real Mac.
- Testing an input also writes down what was said in it, in the language of the station on it
  or one given (`inputs test --language`, `heard` in the API's answer), and says when nothing
  was understood, no speech model is ready or the model is busy. Nothing of it is kept, the
  words included: they go to whoever asked alone. While listening is paused, no test runs: it
  says so, and to resume first.
- The kind of radio a station on an input hears is broadcast unless given, and `stations kind`
  (a change of the station's `privacy`) corrects it; what was kept keeps the kind it was kept
  as.
- Whether an input is a cable or the microphone is a guess, which `--via` (the station's
  `input.via`) corrects, and `stations via` for a station already added. When unsure it is
  the microphone, and adding says so: only an input named Line In or Line Input counts as a
  cable without being told. A microphone's sound is never kept or played, only its words, kept
  as the station's kind of radio keeps text; while a station on a microphone runs, the status
  says so.
- What a station on a microphone writes down stays on this machine until the person lets it
  out (`stations microphone ID out`, `POST /api/v1/stations/{id}/microphone`, an admin call on
  this computer): the microphone hears the room too. Until then other machines, the feed,
  webhooks, pushes, a model that runs elsewhere, the metrics' rows and every token but an admin
  token used on this computer get nothing of it: not its words or alerts, its level, whether it
  runs, its row, nor that a microphone is on. Only the page here and that admin token start,
  stop or change it: to anything else it answers as a station that isn't there, and a resume
  from another machine leaves it stopped. An input that sounds like a
  microphone counts as one whatever a change through the API says; only an admin on this
  computer counts it as a cable (`stations microphone ID cable`). Each listed input says who may
  count it as a cable (`cable` in `GET /api/v1/inputs`, CABLE in `inputs`): it is one already
  (a line input), the person adding it (unsure), or only that admin call (it sounds like a
  microphone); and the list says what the person is told before choosing (`says`: the room a
  microphone hears, and what counting one as a cable means).
- An input's name stays on this machine: only the page here and admin tokens used on this
  computer are told it (`input.device`, the inputs and their test, admin calls made here), and
  a station's input is given only on this computer. A
  station added on an input with no name of its own is called by what it is (Microphone, Radio
  by cable), and why it hears nothing names the input that way too.
- An input unplugged is said, and its station starts again by itself once it is back, found by
  its name. One input is one station; several inputs run at once.
- On a Mac, macOS decides whether a program may record and may ask you; until that is
  answered, and after a no, a station on an input and a test say so and what to do. A question
  unanswered for half a minute is said to be one that can't be shown where Wavescribe runs,
  with where to answer it instead.
- Capture runs in a program of its own, so whatever happens to it, the station says why and
  starts it again. Only the Mac's inputs are listed for now.
- On the page, a radio of your own has a small mark after its name in Read's station list, a
  cable or a microphone, and a microphone's station has no Hear it: its sound is never played.
- While a station on a microphone listens, the page's header says "Microphone on", on every
  page.
- Radio's Add a receiver offers A radio of your own, and the first screen's Radio door a line
  to it: the sound inputs by name with how each is guessed to come in, the kind of radio, its
  language and mode, and Test the sound (the level on the station list's scale, what to do, and
  the words heard, in the language chosen in the form, where the server gives them). Adding
  never waits for a test; an input that sounds like a microphone is added as one, and an admin
  may then count it as a cable.
- A radio of your own is a chip on Radio after the receivers, with its lamp; its row has the
  live level and last words while it runs, else a test since the page was opened or "Not tested
  yet" with Test the sound, then Settings and Start or Stop.
- A radio of your own's settings have its kind of radio and, under it, a microphone's switch
  to let what it writes down leave this Mac (off; an admin on this computer only), and the
  cable choices its input allows, an admin's cable taken back included.

### Medium wave and shortwave *(experimental)*

- An RTL-SDR Blog V4 or V4L tunes from 0.5 MHz, medium wave and shortwave included, in AM.
- Radio names the shortwave broadcast, amateur, marine and aircraft bands below 30 MHz, and its
  ruler starts at 0.5 MHz where a receiver reaches that low.
- A place in a medium-wave or shortwave broadcast band is headed by its kHz, and Go to and the
  bar offer the kHz channel a bare number names there.
- Until a receiver has been opened once, it counts as not reaching below 24 MHz, so a V4 is
  refused there until then; `radio scan`, `spurs`, `bands` and `tune`, and `listen`, open it for
  a moment to read its tuner first, unless another program has it or it is set aside.
- Through the upconverter, a receiver runs at the lower of its own gain and the band's, unless
  you give a gain for that tune or station. A V4 opened for the first time from 24 to 28.8 MHz
  takes that lower gain as soon as it says it is a V4, not at the next restart.
- Through the upconverter, a receiver that keeps overloading steps its gain down by itself, one
  step of its tuner's table at most once a minute, down to its lowest; it never raises it, and
  a gain you gave there is left alone. Clipping in bursts, as a fading station's, counts. The
  step lasts while the receiver stays open where it is with the same settings; tuned elsewhere,
  with its settings changed, closed, or with Wavescribe started again, it goes back. Its details
  say "Lowered: the receiver was overloading.", and each step is a line in `radio events` and
  `GET /api/v1/radio/events`; the Radio page's map doesn't draw them yet.
- A station added from the hand tuner keeps a gain given to the hand tuner, and asks first when
  that would change the receiver's other stations; a step down the receiver took by itself is
  never kept.
- A long wire and a loop are the antennas made for these bands; any other is *possible* there
  at most.
- A find in a shortwave broadcast band, taken in through an upconverter, is a signal to hear
  first, not a station. Scans offer nothing on medium wave yet: go to a station by its kHz.
- A scan of everything covers 24 to 1766 MHz, and a look around doesn't go below 24 MHz yet.
- Single sideband, which most amateur, marine and aircraft voices below 30 MHz use, isn't
  demodulated yet: it gives a garbled hiss, not words.
- A receiver no longer listens for a moment to a find in a single-sideband band: heard as AM,
  its hiss could be taken for speech. The find says the single-sideband note instead.
- A find on medium wave or shortwave broadcasting is listened to for a moment as AM, on the
  band's own AM channel (9 kHz wide; 10 kHz on medium wave in the Americas), on a receiver
  whose window takes it in. A look around doesn't go to shortwave yet:
  a receiver you put there, or asking, is the way.
- You can ask for a moment's listening to a signal (`POST /api/v1/radio/moment`,
  `radio moment`): it says speech, music or neither, and with speech offers to add it, "Sounds
  like French. Add it as a station in French?", or "Speech heard. Which language is spoken?"
  with no guess. Nothing is added, and no words or sound are kept; what it heard is kept with
  the find, as a probe's is. A find's ladder carries the same offer. It listens through a
  receiver, so it waits for the terms of use as they are now, as other new starts do.
- On Radio, a find that speaks shows its offer above **Add as a station**, and Add opens in
  the language it sounds like, or asks which. **Listen for a moment**, under a find or a
  frequency, asks for one there and says what it heard as it goes, or why it can't.
- Tested on one V4L with a few metres of wire on its whip: two strong shortwave broadcasters
  came out as text; weaker ones gave fragments or nothing. What wasn't tested is in
  [RADIO.md](docs/RADIO.md#medium-wave-and-shortwave).
- 12 m and 10 m (up to 29.5 MHz) are now amateur radio, and 25.67–26.1 MHz shortwave
  broadcasting, on every receiver; all three were private radio before. The kind decides what
  is kept.

### Listening by hand

- Hear it plays any frequency a receiver reaches, as an ordinary radio would: digital radio too,
  which sounds like noise, since nothing here decodes it. A `note` beside each act in
  `kind_rules` carries the sentence that says so, on digital radio's `hear`. Hearing a digital
  frequency is no longer refused with `fact`. Hear whoever talks skips digital channels and
  counts them (`skipped_digital`) rather than refusing the list; a list of nothing else is
  still refused with `fact`.
- Hear it starts with the squelch open on medium wave, shortwave broadcasting, the
  single-sideband bands and digital bands, so hiss and a weak station under it play as on an
  ordinary radio, where the automatic squelch gave silence; elsewhere it starts automatic.
  `squelch_db` left out takes the band's (`hear_squelch` in the band plan), null chooses
  automatic, as `radio hear --squelch open|auto|<dBFS>` does. Stations keep their own squelch.
- The hand tuner (`POST /api/v1/radio/hand/{id}`) starts with the band's squelch as Hear it
  does, and takes null for automatic. A station made from it keeps a level the person set, never
  the open one.
- The hand tuner says its closed squelch as Hear it does (`squelch_words`, `squelch_lowest_db`);
  to a token not given that kind of radio, `squelch_words` is left out, as `squelch_open` is.
- While its squelch is closed, Hear it says so ("Quiet: nothing here is strong enough to open
  the squelch.", `squelch_words`) with the level that opens it (`squelch_lowest_db`).
- A wide signal that isn't FM radio says what Hear it will give: what an FM or AM radio makes
  of it (`hear_note` on a scan's find, a heard entry's, the plan's and a mark's).
- The listening bar steps with two pairs of arrows beside the frequency: the step, round the
  step menu, and **Next signal**, which goes to the next signal a receiver's window holds from
  any page (⌥↓ ⌥↑). Each arrow says where it goes and its key; at an end it is dimmed and says
  why. A held step goes on, once and then three times a second. The keys are named once, until
  one is used. On a phone the pairs take a row of their own.
- The step menu says "12.5 kHz steps" and "Channel by channel", the band's own first.
- On medium wave and shortwave the bar's frequency is in kHz, and a bare number typed there is
  read as kHz where a receiver reaches that, else as MHz (94.1 goes to 94.1 MHz). Under it, the
  channel heard where the band lists channels, and outside every band "Not in a band" with how
  it is heard (it said "Not in a known band").

### The Radio page

- Choosing a band, or a station in Your stations, opens a close-up: its receiver's lane takes
  the dial with a picture fine enough to tell stations 5 kHz apart, the other lanes fold to one
  line each, and its head has a chip for each band in the window. Its scale ticks each step or
  channel, a click lands on the nearest step, the edge of the window offers to move the
  receiver, and a band with nothing on the air says so. While it is open, + − 0, the wheel and
  a drag zoom and scroll the close-up, not the scale, and pointing at Next signal rings where it
  goes.
- On a phone, a receiver's row in Radio's list opens to the same close-up as rows: the band
  chips, a strip of the newest fine picture with a mark for each signal, and the signals in
  frequency order. A tap hears one, or opens it in Go to where hearing it asks first.

### The API

- `GET /api/v1/receivers/{id}/closeup` looks closely at part of a running receiver's window: fine
  power bins (about 300 Hz each over 300 kHz), in the waterfall's rows, while asked. Clients that
  don't ask see no change.
- The page's own reads leave no audit line: with Radio open, the log kept a line for each of
  its requests, 14,000 an hour, and 17,600 with a close-up open too, as measured. What it does,
  and a read refused, still leaves one, as every request with a token does.
- After the terms of use change, nothing new starts on the radio until they are accepted again,
  through `/api/v1` as on the page: starting or making a station, following a plan, a scan, a
  look around, checking a place or a receiver, moving one or giving it a new centre or sample
  rate, undoing a move, keeping a loan, its spectrum, the hand tuner and the ear answer 409
  `terms` first, and a waterfall asked for opens no idle receiver. What runs carries on, and a
  receiver's gain, ppm or antenna can still be changed.
- The `wavescribe radio` commands that reach a running Wavescribe, and `token`, `terms`, `jobs`,
  `setup`, `doctor`, `models remove` and the home commands, go through `/api/v1`.
- The page's own routes for those are gone, and for the hand tuner, roles, kept policies,
  confirmations, models and downloads.
- The page hears by hand, lends a receiver to it and lets go of the hand tuner through
  `/api/v1`: `/api/manage/ear…`, `/api/manage/receivers/{id}/loan…` and
  `/api/manage/live/{id}` are gone (404). Use `/api/v1/radio/ear…`,
  `/api/v1/receivers/{id}/loan…` and `DELETE /api/v1/radio/hand/{id}`: they refuse with 409
  where those gave 400, and a remembered answer other than `ask` or `always` is `bad_request`.
  `/api/v1` never reads `acknowledge` in a body: a client confirms a kind of radio with
  `POST /api/v1/radio/confirmations/{kind}/listen` (an admin token's call), which the 409 names
  as `confirm`.
- The page lists, adds, changes, starts and stops stations, reads the machine's health, and
  moves a receiver, undoes the move, sets it aside and reads its spectrum through `/api/v1`:
  `/api/manage/stations…`, `/api/manage/status` and `/api/manage/receivers/{id}/move`, `…/undo`,
  `…/set-aside` and `…/spectrum` are gone (404). Use `/api/v1/stations…`, `GET /api/v1/health`
  and `/api/v1/receivers/{id}/…`: they refuse with 409 where those gave 400; a body of the wrong
  type is `bad_request` (400), a frequency in a string included (`mhz` is a list of numbers,
  `center_mhz` a number), and the refusal says the shape it takes with an example
  (`body.mhz must be array, e.g. [145.5]`); and `GET /api/v1/stations` has no `errors` or
  `devices` (the receivers are `GET /api/v1/receivers`).
- A refusal for want of a confirmation to listen (409 `acknowledge`) no longer tells a client to
  set `acknowledge = true`, which `/api/v1` doesn't read: its words end with the call that
  confirms the kind, as its `confirm` does. Every such refusal (`acknowledge`, `unconfirmed`)
  names its `kind`, `act`, `says` and `confirm`: switching on a station that is off until its
  kind is confirmed named its kind only as `privacy`.
- Adding a station or a band watch of a kind of radio that asks first says on the page what to
  do: tick the sentence above, then add it again; the server's sentence is under Details.
- A station in `GET /api/v1/stations` describes its receiver and frequencies (`device`,
  `fm_mhz`, `mhz`, `watch`), why its receiver doesn't hear it (`out_of_reach`), which receiver
  writes it or why it waits (`receiver`, `pinned`, `kept`, `written_by`, `waiting`,
  `waiting_on`) and `listen_only`; a receiver's spectrum line its `t`, `center_hz`,
  `sample_rate` and `clipped`. The answers are unchanged; their description now says so.
- The page reads the radio view, a receiver's waterfall, the marks, what happened by band, the
  notes and the achievements, ignores or forgets a mark and notes a frequency through `/api/v1`:
  `GET /api/manage/radio`, `/api/manage/radio/receivers/{id}/waterfall`,
  `/api/manage/radio/marks…`, `…/events`, `…/notes…` and `…/achievements` are gone
  (404). Use `GET /api/v1/radio`, `GET /api/v1/receivers/{id}/waterfall` and
  `/api/v1/radio/marks…`, `…/events`, `…/notes…` and `…/achievements`: a query or body
  of the wrong type, and a range of events out of its bounds, is `bad_request` (400).
  `GET /api/v1/radio` and `GET /api/v1/radio/events` describe their rows: a band's steps,
  channels and regions, a found frequency's `ladder`, the antennas' catalogue and the tools
  here, and each event with the fields of its kind. The answers are unchanged.
- The page scans, looks around, reads and follows the plan, and saves, forgets and checks the
  finds through `/api/v1`: `/api/manage/radio/scan`, `…/look`, `…/plan` and `…/found…`
  are gone (404), and with them the whole of `/api/manage`. Use `/api/v1/radio/scan`,
  `…/look`, `…/plan` and `…/found…`: they refuse with 409 where those gave 400, and a
  body of the wrong shape, an empty `groups`, `receivers` or `places` for a look among them, is
  `bad_request` (400), as an empty `groups` is for `POST /api/v1/radio/look_around` (no longer
  `no_groups`) and an empty `receivers` for `…/found/check` (left out or null, it is every
  free receiver). The page confirms each kind ticked on the plan's sheet by its own call before
  it follows the plan, so the confirmation stays even when following is then refused.
- `/api/pause` and `/api/resume` are gone: use `POST /api/v1/pause` and `POST /api/v1/resume`.
- New: `GET /api/v1/hello`, `POST /api/v1/notify/test` and `POST /api/v1/notify/{id}/{answer}`.
- Receivers give `tuner_reach`, `gain_in_use_db` and `gain_capped`.
- Where a receiver's tuner doesn't go, the refusal is `not_reached`, most often `out_of_band`
  before; a window across a V4's switch at 28.8 MHz is `path_switch`.
- A station on `device: any` is refused `not_reached` when no receiver here is known to go there.
- `bad_language` (400) refuses a home language that isn't a BCP-47 tag, and `from_file` a
  station that lives in the stations file.
- `not_found` answers for a receiver nobody set up. A policy for broadcast radio, or a number
  in a query that is `nan` or `inf`, is a 400 `bad_request`.
- Hear whoever talks takes a whole band's channels in one request, so the whole airband starts.

### The Mac app

- The main menu and the menu-bar menu are tested item by item; the menu-bar menu lists only
  what works.
- The app holds one `wavescribe` command, and the server starts through it.
- An app that can't run its Python says it is damaged and should be installed again.
- One script trims the app's Python.
- The disk image holds Read Me First.txt with the steps of the first open.

### Checks

- `scripts/check.py` runs every check CI runs, as named steps; `--list` shows them.
- The pre-commit hook runs the quick steps: the commit checks and the import layers.
- Code a change adds meets the new-code rules at the commit and in CI: a reason on every ignore,
  `Any` or `cast()`, function and file sizes. Older code's counted faults, one home per job
  among them, may only fall, and `check.py` syncs the environment to `uv.lock` exactly.
- The Mac app's Swift code is checked with swift-format from Xcode 27.1, skipped with a warning
  where that isn't installed.

### Faster and fixed

- Taking back listening to a kind of radio stops listening to it at once. A receiver could
  still start listening to it for a moment for up to five seconds after, and one listening
  already, or whose sound was still to be judged, went on and kept what it heard with the
  find, its language included. A scan by hand or Hear whoever talks over channels of more than
  one kind, resting on another kind, went on stopping on that kind's channels and playing
  them: it now leaves them out at once and goes on with its others, or stops where it is when
  none is left. A moment asked
  just before now ends at once and says listening to its kind was taken back, instead of
  saying two minutes later that it wasn't listened to in time.
- Asking for a moment goes by the find's own kind of radio, the one it is held and shown under,
  where it is stricter than its place's: a token not given that kind is refused, and told
  nothing of what was heard. That kind's confirmation is asked, instead of the place's (which
  could say its shape holds no sound), and `radio moment` names the `radio confirm` command
  that gives it.
- A scan naming FM stations waits up to 10 seconds for the receiver to open, as a sweep does,
  instead of 5, so a slow open no longer leaves a stretch of stations unnamed. Where no sound
  came at all, the scan's warnings say which stations stay unnamed, and the log says `no_iq`.
- A find takes the stricter kind a new region gives its place, at once, in the marks, the list
  of what scans heard and the saved scans: it is shown, kept and listened to for a moment as that
  kind, never as the kind it was first found as. A saved scan's spectrum goes flat where the new
  region has private radio. The change says so as it is made, on the page, in the API's answer and
  by `setup where`: how many finds now count as private radio, and that where they were heard is
  no longer kept.
- With digital radio let out and private radio not, words the person meant to keep private
  left as digital radio's: from a station of another machine set private once its sender said
  digital, and a line its sender said was private on a station classed digital. Anything
  digital radio was let out to had them: a token given digital radio but not private, the
  feed's readers, pushes to another Wavescribe, and webhooks sent the alert. A watch
  reaching private radio could be made, and the log could write the edges of a range reaching
  both. Private radio now counts as the stricter of the two for keeping, showing and giving.
- What was kept before goes by the same rule as it is read: a line or an alert leaves only
  where both the kind it was kept as and its station's kind now may. What an earlier version
  kept of a station of another machine classed digital, with no kind or as digital radio's,
  leaves only where private radio may, since some of it may be what its sender said was
  private, and an alert kept so stays here as private radio's does. That is only for what was
  kept before this version last started after an earlier one, which the store notes without
  changing any row, by the lines and alerts kept by then, not by their times, so neither a
  sender's clock nor this machine's moves one past it: what is kept and raised since carries the kind its sender said, so an alert raised now
  on such a station goes by that and the station's kind, as its live lines do, and an alert
  kept before, heard on broadcast too, no longer names the station. No line or alert kept
  here is removed, and the kind a line was kept under is not rewritten: each line is kept as
  long as the kind it was heard as keeps it, whatever its station's kind is now. A delivery
  of an alert that now stays here, still waiting for a webhook or a push, is let go unsent.
- Commands start faster: scipy's FFT loads only when it is first needed.
- A short listen to a find may say which language it sounds like, where a speech model that
  tells languages apart already runs: a guess, never the station's language. It never loads a
  model for that.
- Whoever accepted the first terms of use is told each change in the second, on the page and
  in the terminal.
- Every radio command refuses a `--gain` of 0 dB or below.
- `setup`, `models remove`, `stations translate`, `jobs` and `token make` give refusals in their
  own words, never a route or a request body.
- Stopping while work drains no longer drops a call still writing, and says when a worker has
  died.
- A full disk is said until a line is kept or room comes back.
- Model files cut short are found, and downloading again fetches what isn't whole.
- A playlist over 16 KB, or a search over 200 characters, is said so with nothing sent.
- The guides and the page say that translated alerts reach the page and the feed, and that a
  webhook gets an alert in the notification and voice languages.
