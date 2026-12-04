# Changelog

What changed in Wavescribe, newest first, by theme. The guides say how each part works now.

## Unreleased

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
  you give a gain for that tune or station.
- A station kept from the hand tuner keeps the gain it was heard at, and asks first when that
  would change the receiver's other stations.
- A long wire and a loop are the antennas made for these bands; any other is *possible* there
  at most.
- A find in a shortwave broadcast band, taken in through an upconverter, is a signal to hear
  first, not a station. Scans offer nothing on medium wave yet: go to a station by its kHz.
- A scan of everything covers 24 to 1766 MHz, and a look around doesn't go below 24 MHz yet.
- Single sideband, which most amateur, marine and aircraft voices below 30 MHz use, isn't
  demodulated yet: it gives a garbled hiss, not words.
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

### The API

- The `wavescribe radio` commands that reach a running Wavescribe, and `token`, `terms`, `jobs`,
  `setup`, `doctor`, `models remove` and the home commands, go through `/api/v1`.
- The page's own routes for those are gone, and for the hand tuner, roles, kept policies,
  confirmations, models and downloads; of the hand tuner's, `DELETE /api/manage/live/{id}` stays.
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
