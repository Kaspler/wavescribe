# Models per capability and per language

Every model listed here has a licence that passed [LICENSING.md](LICENSING.md). The real
selection lives in a `models.toml` registry: pinned revisions, licence fields and language lists.
This page explains the defaults.

## How a language gets served

1. A station declares its source language (BCP-47, e.g. `pt-PT`).
2. The registry (`registry.py`) picks the **first model in the ASR chain** below that supports that language and is installed.
3. Keyword matching folds case and accents the same way for every script, and stems with Snowball where it has the language; scripts written without spaces match as substrings ([ARCHITECTURE.md](ARCHITECTURE.md), *Alerts*).
4. Keyword packs come from `config/keywords/<lang>.toml`. Examples are shipped for nine languages (`de`, `en`, `es`, `fr`, `he`, `it`, `pl`, `pt`, `uk`), each `<lang>.example.toml`, not yet for every language of the example station lists; a pack of your own for a language takes its place. A language without a pack gets no topic rules; it still gets rules with their own words in that language, and the LLM rules, which are language-agnostic ([GETTING_STARTED.md](GETTING_STARTED.md#7-get-alerts)).
5. Translation goes continuously to each `translate_to` language (the first is primary), and alerts also into `alert_languages`.
6. TTS uses the voice configured for each target language.

## Speech recognition chain (default order)

| Order | Model | Licence | Languages | Why it's here | Runtime |
|---|---|---|---|---|---|
| 1 | **Parakeet-TDT-0.6B-v3** | CC-BY-4.0 | most European languages | Fast and accurate. The European Portuguese training data suits Portuguese stations. | parakeet-mlx |
| 2 | **Whisper large-v3-turbo** | MIT | about 100 | The fallback for every language Parakeet doesn't cover | mlx-audio |

Also registered, used only when chosen for a station or put in the chain under Settings → Languages:
Whisper large-v3 (Apache-2.0), Nemotron 3.5 ASR streaming 0.6B (OpenMDW-1.1), Qwen3-ASR 1.7B
(Apache-2.0, strong on Asian languages and Arabic) and Voxtral Mini 4B Realtime (Apache-2.0), all
through mlx-audio.

The pt-PT bake-off measured speed and failure modes ([MEASUREMENTS.md](MEASUREMENTS.md)), not
word error rate: there are no reference transcripts. Whisper large-v3-turbo is the chain's
fallback for languages Parakeet doesn't cover (Hebrew in the world stations).
The order rests on that one language; the models weren't compared on any other.
To compare them on another: `uv run wavescribe record <station id> --minutes 15` saves a clip of an internet
station under `data/bakeoff/` (broadcast audio is copyrighted: keep it to yourself), and
`uv run python scripts/bakeoff.py data/bakeoff/*.wav --models parakeet-tdt-0.6b-v3,whisper-large-v3-turbo
--language es-ES`, from a source checkout, runs each model over the same utterances and reports their speed and how far
they agree, and the word error rate once a speaker of the language has corrected the reference
file it writes.

**Language identification:** Whisper's built-in language ID identifies a new stream's language
when a program checks a station's address with `detect: true` (`POST /api/v1/probe`; it listens
for 20 seconds). It also gives a second opinion on lines the ASR checks
flagged as another language than the station's (`asr/recheck.py`): Parakeet can't be told the
language and sometimes renders the station's speech in English. Whisper's language ID (one
encoder pass and one decoder step, `MlxAudioTranscriber.identify_language`) listens to the
line again; if it hears the station's language, Whisper transcribes it with that language
given and its text replaces the flagged one when it passes the checks. Any installed Whisper
that covers the station's language does it, the ASR chain's first (large-v3-turbo by default);
none is downloaded for it, and without one a log line at start names the model to fetch. The
Whisper stays loaded while the stations it serves run (about 1.6 GB). What a re-check costs in
time and GPU wasn't measured ([MEASUREMENTS.md](MEASUREMENTS.md)).

The re-check is **on** by default, as it always was: with a Whisper installed, flagged lines
are listened to again. It can be switched off, from the next flagged line, for every station:
**Listen again to lines heard as another language** in Settings → Languages, under Speech
recognition, which also says how many lines were written again since Wavescribe started, or
`POST /api/v1/recheck` with `{"on": false}` (`{"on": true}` switches it back on; `GET` says
how it stands and which Whisper would do it), or `uv run wavescribe models recheck off` (`on`,
or nothing to see how it stands), kept in `config/ui.toml` as `[asr] recheck = false`, which
`serve` and `listen` both read. Switched off, flagged lines stay as heard,
dimmed, and raise no alert above low, as without Whisper; Whisper isn't loaded for it, and one
loaded already is let go like any idle speech model, about five minutes after its last use. A
station whose own speech model is Whisper is not affected.

## Translation

| Role | Model | Licence | Languages | Runtime |
|---|---|---|---|---|
| **Continuous, alerts, secondary languages, LLM rules and questions** | **Qwen3.5 9B** 4-bit | Apache-2.0 | 201 | mlx-lm (GPU). Beat MADLAD on speed and quality ([MEASUREMENTS.md](MEASUREMENTS.md)) |
| **CPU fallback** | **MADLAD-400 3B** int8 | Apache-2.0 | 419 | CTranslate2 (CPU). Unsafe: in our tests it invented facts in translation |

NLLB-200 and SeamlessM4T are **restricted** (non-commercial; see below). Hunyuan-MT is not listed (its licence excludes the EU).

## Embeddings

Not used: search is FTS5 trigram matching, and rules are keywords or LLM checks.

## Speech vs music

**Silero VAD finds speech, then YAMNet checks each utterance** (`gate/yamnet.py`). Silero treats
singing as speech, so without the gate every song reaches ASR and comes back as lyrics or
invented text.

**YAMNet** (Google, Apache-2.0) runs as MediaPipe's LiteRT build: a 4 MB model, ~60 MB install
with LiteRT, 0.16 s of one CPU core for 3 minutes of audio, 80 MB RAM (2026-11-22).

**Measurements** on 14 minutes from four Portuguese stations (news, a documentary over a music
bed, fado, funk and pop), YAMNet's scores per 0.975 s window, checked against ASR text per
5 s block:
- Inside songs, **no window scored Speech above 0.02**, and Music was 0.55–0.99, sung lyrics
  included.
- Talk, even over a music bed or jingles, always had windows with Speech ≥ 0.17, though
  Music sometimes outscored it.
- The "Singing" class almost never fired, so the gate doesn't use it.

**Rule** (`gate.decide`): an utterance is music when **no window reaches Speech 0.1 and mean Music
≥ 0.3**. A DJ talking for one second over a song keeps the whole utterance, because a missed
announcement costs more than a transcribed chorus. Synthetic tests: a Karplus–Strong plucked
melody → music (0.97); `say` speech → speech; speech mixed over the melody → speech.

**Live** (Antena 1, 4 minutes of a 1950s rock'n'roll programme): 9 song fragments dropped
(19 s) and about 4 short lyric lines leaked. Old mono recordings with dry vocals look like
speech to YAMNet; the hallucination filter is the second line of defence. Talk was never
dropped. Every verdict is logged (`gated`; passes at debug level), so a long run can be used to
retune the thresholds.

## Text language identification (ASR checks)

**py3langid** (BSD-3-Clause, 97 languages, a 4.4 MB model, numpy only) flags transcripts that
are clearly not in the station's language. On 101 real transcripts from Portuguese
radio, every Portuguese sentence of 20+ characters scored p(pt) ≥ 0.14, and lyrics and English
clips mostly ≤ 0.013, so the flag fires below 0.05. Shorter texts get no verdict ("Foi preso."
reads as Romanian). Languages py3langid doesn't know get no verdict either.

**Alert translations.** On a synthetic civil-protection bulletin, Qwen3.5-9B's translation was
accurate except for one idiom: *Última hora* ("breaking news") came out as "Last hour".

**Remarks instead of translations.** Given recognition gone wrong, Qwen3.5-9B sometimes writes
about the text instead of translating it ("I cannot translate this word…", "the meaning is
unclear due to recognition errors") or adds a note in brackets. The prompt gives it a fixed
reply for that, `[[untranslatable]]`, and every reply is checked before it is kept
(`translate/checks.py`, [ARCHITECTURE.md](ARCHITECTURE.md)). On 32 invented garbled lines and
fragments in ten languages, greedy, it gave the fixed reply 2 times and an apology once (left
out by the check), and translated the other 29 as best it could, word for word or with an
invented meaning, which no check can tell from a translation; 36 invented short ordinary lines
in 12 languages ("Ja.", "Bonsoir.", a name) were all translated, none refused. Over 25,000
stored translations, the check left out 3, all such remarks (from Portuguese and
Hebrew), and cut a note out of 8 more.

## TTS for spoken alerts

| Option | Licence | Notes |
|---|---|---|
| macOS `say` | Apple macOS licence | Default on macOS. Voices for many languages (download them ahead of time). **Local playback only**: never record or rebroadcast it. Voices include Daniel (en-GB), Anna (de-DE) and Mónica (es-ES). `say -v <missing voice>` silently falls back to the default voice, so Wavescribe checks the voice list first. |

## Opt-in and restricted models

None is registered: the tiers and the licence gate exist, and no model uses them. Such models are never the default. The user unlocks them per model with `wavescribe models fetch <id> --accept-license <license-id>` (or `wavescribe models accept <id> --license <license-id>` for weights already on disk); restricted models also need `--non-commercial`. Until then, chains skip them. `wavescribe models list` shows which are accepted.

| Model | Tier | Licence | Why someone might want it |
|---|---|---|---|
| TranslateGemma 4B/12B/27B | opt-in | Gemma Terms of Use | Possibly better MT quality (not compared with MADLAD or Qwen3.5 here) |
| Gemma 3 / 3n | opt-in | Gemma Terms of Use | 140+ languages, small sizes |
| NLLB-200 (600M–3.3B) | **restricted ⚠ NC** | CC-BY-NC-4.0 | Direct translation between 200 languages, no pivot |
| SeamlessM4T v2 | **restricted ⚠ NC** | CC-BY-NC-4.0 | Speech → text translation for ~100 languages |
| Meta MMS (ASR + LID) | **restricted ⚠ NC** | CC-BY-NC-4.0 | 1,100+ languages |

## Will it fit? (Settings → Languages)

That page marks each model **Fits this Mac**, **Fits, but tight with the others** or **Too big
for this Mac** on the machine the app runs on (`catalog/models.py`), with the numbers under the
model's Details:

- **Usable memory** is unified memory minus 6 GB for macOS and other apps, capped at Metal's
  working-set limit (`recommendedMaxWorkingSetSize`, measured through MLX: 51.8 GB on the 64 GB
  M1 Max).
  `WAVESCRIBE_MEMORY_GB` (a number of GB) stands in for the unified memory, and the
  working-set limit is then estimated from it (2/3 up to 36 GB, 3/4 above), so the page chooses
  as on a Mac that size: with `16`, 10 GB for models.
  On another system Wavescribe knows no graphics card's own memory yet: it counts the
  computer's memory the same way, with the working-set limit estimated, and the page calls it
  memory, not unified memory.
- **Each model's need** is its weights times an overhead. The weights come from the files on
  disk, or from the repository's file listing before a download.

  | Kind of model | Need |
  |---|---|
  | ASR | weights × 1.2 |
  | CTranslate2 translator | weights × 1.3 |
  | VAD, music gate | weights × 1.5 |
  | LLM | weights × 1.1, plus a KV cache for 8k tokens estimated from its size |

- **Fit:** the models already loaded are counted too. Above 70% of what is left, a model is
  "tight".
- **Speed:** an LLM's tokens per second can't exceed memory bandwidth ÷ weights (Apple's figure
  for the chip). The page shows that as an upper bound, not a measurement.
- **Recommendations:** what the person's choices need, filtered to models that fit: the
  chain for each language a station is written down in (a station only listened to needs
  none), and the translation chain only once a language was chosen to translate into (the
  home's, under Translate into, or a station's). Until then the translators are offered as
  optional (`optional.translation` in `GET /api/v1/models`), since Qwen3.5 also writes
  summaries, answers questions and reads LLM rules (`llm` names that model), and they are
  left out of **Download what's missing** and of the disk room it counts.
- **A plan before any station** (`GET /api/v1/models/plan`, `wavescribe models plan`):
  from what the person wants (written down, translated, or summaries and answers too) and the
  languages, the models for this Mac, job by job. Each job recommends one model and offers the
  others, each with why, its download size, the memory it needs, and whether we tested it or
  only its makers list its languages.
  - **Together:** the recommended models fit this Mac's budget together. Models measured
    loaded together count by that measurement (`[[measured_memory]]` in the registry), the
    rest by their estimate, and the plan says which (measured, or about). Measured at the peak
    ([MEASUREMENTS.md](MEASUREMENTS.md)): Parakeet and Qwen3.5 9B 7.9 GB, Whisper large-v3 turbo
    and Qwen3.5 9B 8.4 GB, all three 10.1 GB. So a 16 GB Mac (10 GB for models) gets two of
    them: Parakeet and Qwen3.5 where every language is named and Parakeet knows it, Whisper turbo
    and Qwen3.5 where the language is detected (turbo then writes every station, since all three
    don't fit). An 8 GB Mac isn't measured yet: there the plan counts by estimates and says what
    doesn't fit, and why.
  - **Order:** models with a `tested` line come first, then the chain's order, then the
    registry's other models of the kind. A model already downloaded that fits comes first:
    it is the one that runs.
  - **Stronger:** a model listed as doing a job better (`stronger_than` in the registry) is
    offered on a Mac with room for it beside the others, never recommended on that alone:
    Whisper large-v3 over Whisper turbo. For a job with nothing stronger listed, the plan says
    so. Nothing listed is stronger than Qwen3.5 9B or Parakeet.
  - **Doesn't fit:** a model too big for this Mac is shown with why, not hidden.

  A job this Mac can't run says why. The fields are in
  [API.md, "The model plan"](API.md#the-model-plan).

"Tested" means measured on this project's M1 Max (the results above);
catalogue models are always untested.

## Bring your own model

To use a model that isn't in the registry (no licence, a private fine-tune, an excluded territory), add it to the gitignored
`config/models.local.toml` (see `config/models.local.example.toml`). The engine loads it if a
backend supports its format. These models (tier `byo`) are in no order as Wavescribe ships it:
name one with `--asr <id>` or `--translator <id>`, or, once it is installed, put it in a job's
order under Settings → **Languages** (**Add to the order**), where it stays like any other
model. A Whisper of your own re-checks lines heard in another language, like the listed ones,
when its id has "whisper" in it or its entry says `family = "whisper"`; before it is downloaded,
that is also what offers it to a station in language `auto` (once on disk, the model itself says
whether it tells languages apart). The app warns about unknown licences and unpinned
revisions, and complying with the licence is your responsibility.

A model found with **Find more models** (the online search) downloads only its weights,
settings, tokenizer and vocabulary files, never code. One that asks to run a program of its own
as it loads is not offered there, and one downloaded before is not loaded; the page says why.
Adding such a model here is the way to use it anyway: what it runs is then your choice.

## Run a job somewhere else

By default every model runs inside Wavescribe on your Mac. The assistant (questions, digests,
rules in words, the checks of keyword alerts and rule suggestions) can instead run in a model
program you already have, or on an online service with your own key. Translation and speech
stay built in for now.

**What leaves this Mac, in each place:**

- **Built in** (the default): nothing.
- **A model program on this Mac**: nothing leaves the Mac. The program gets what the built-in
  model would. (A model the program runs on its maker's servers, like an Ollama cloud model,
  counts as online.)
- **A model program on another computer of yours**: the question, rule or check, with the lines
  of radio it needs, goes over your network to that computer, and only lines of the kinds of
  radio that may go online (broadcast radio, unless you allow another kind).
- **Online**: the same, to the service you chose, with your key: broadcast radio's words, and
  another kind of radio only after you turn it on and confirm it.

Nothing goes to another computer or online until you choose that place; online is off until
then, and every kind of radio but broadcast stays here until you turn it on as well. The first
start and Settings start from the built-in model.

**Where it can run:**

- **Built in** (the default): the translator model, when it is one that answers (Qwen3.5).
- **A model program you run**: Ollama, LM Studio, the llama.cpp server, oMLX or mlx-audio, Jan
  or Osaurus, or any program that answers the common chat request format (`/v1/chat/completions`
  and `/v1/models`). On this Mac, or on another computer at an address you give. Wavescribe
  never starts, installs, updates or removes anything in it: it lists the program's models
  through the program's own API and asks for answers, nothing else.
- **Online**: a service that answers the same format, at its `https://` address, with your key.

None of these models is tested by Wavescribe: the page, `wavescribe jobs` and the agent tools
say "not tested by Wavescribe" beside each one. Their terms, and what they cost, are between you
and whoever provides them.

**On the page:** Settings → **Languages**, under **Where models run**. Each job has one line
that says where it runs and how it fares ("Runs on this Mac, in the built-in model, Qwen3.5
9B"); translation and speech recognition say "Always on this Mac". **Change…** opens the four
places in place:

- **On this Mac, in the built-in model.**
- **In a model program on this Mac.** **Look for programs on this Mac** asks the usual ports
  only when you press it, and lists each program it finds with its models to pick from; **Type
  its address instead** is there for one on another port.
- **On another computer of yours**, at an address on your own network. A plain `http://`
  address shows the warning and needs its own tick; no key is sent over it.
- **On an online service**, at its `https://` address, with your key.

The key field is write-only: once kept, the page shows only dots, where it is kept and its last
four characters, with **Replace** and **Forget**; the key is never shown again, on the page or
anywhere else. **When it fails** chooses between the built-in model answering meanwhile and
nothing answering until it's back. **Use it** sets the place, keeps a key you typed, and tests
it: the line under it says what the test found (it answered, in how long, and whether the
program lists the model). **Test now** is beside the line while it fails or counts as online.

**What may go online** lists the kinds of radio by the names Wavescribe gives them, under one
line on what going online means: broadcast radio always goes; every other kind has a switch,
off until you turn it on, with that kind's own plain warning beside it (for walkie-talkies and
other private radio: fine for your own radios, but passing on other people's conversations is
against the law in many countries). A kind with nothing of it to send says so as a fact: there
is no digital decoder, so nothing of digital radio is sent today. Turning one on asks for that
kind's own confirmation first, unticked, in the sentence [Radio's confirmations](RADIO.md#what-wavescribe-asks-you-once-per-kind)
use ("I may let what Wavescribe hears on … leave this Mac …"); the switch stays off until you
tick it, and the confirmation is taken back on the same row. A kind switched on whose
confirmation was taken back says it waits, with the tick to give it again.

While what the assistant is sent leaves this Mac, the header shows a mark before the lamp:
**Online**, or **Another computer**, with **· paused** after it while the outside model fails and
the built-in model answers, or **· not answering** while it fails with nothing to answer
instead. It opens a few lines and the way to this section. An answer made elsewhere says so
under it, in the words kept with it ("Answered on another computer of yours by …", "Answered
online by …"), and so does an alert a model raised or checked; a question names the stations
it left out. The first start names these places beside the jobs that can use them, to set up
later.

**Setting it up in the Terminal.** `wavescribe jobs look` finds the model programs answering on
this Mac now (it asks `127.0.0.1` and `::1` on their usual ports, only when you ask). Then:

```sh
uv run wavescribe jobs set assistant --source program --program ollama \
    --address http://127.0.0.1:11434/v1 --model qwen3:8b
uv run wavescribe jobs test assistant
```

For an online service, `--source online` with its `https://` address, then
`uv run wavescribe jobs key assistant`, which asks for the key without showing it. The API
for programs does the same ([API.md](API.md#where-the-assistant-runs)): an admin token sets
the source, keeps the key and lets a kind of radio go online, each its own call. No agent tool
takes a key.

**The key** is kept in the macOS Keychain, for the address's host only; with
`WAVESCRIBE_KEY_STORE=file`, in `config/keys/`, readable by you only. It is never written in
`config/ui.toml`, an address, the log, `doctor`'s report or any answer: they say only that one
is kept, where, and its last four characters. `WAVESCRIBE_KEY_ASSISTANT` in the environment
works too, read once at start and taken out of the environment; it goes only to the host the
job had at that start, so after you change the address it is sent nowhere until you keep a key
for the new one.

**What is sent.** Only a program on this Mac that runs the model here gets what the built-in
model gets. Everything else, another computer of yours included, gets only what may go online,
and by default that is broadcast radio's words:

- the lines of every other kind of radio stay on this Mac until you allow that kind
  (`wavescribe jobs online amateur on`, or `online = true` under
  [`[radio.policy.<class>]`](RADIO.md#you-decide-what-is-kept)), which waits until you have
  confirmed you may let that kind leave this Mac, the same confirmation the feed and webhooks
  wait for ([once per kind](RADIO.md#what-wavescribe-asks-you-once-per-kind)); taking it back
  stops it going online too. In some countries passing on what was heard there is against the
  law, and you take responsibility for it;
- private radio (walkie-talkies, business radio, unlisted frequencies) is no different: off
  until you turn it on and confirm. That is fine for your own radios; passing on other people's
  conversations is against the law in many countries, so check yours. Wavescribe has no digital
  decoder, so there is nothing of digital radio to send today;
- a question leaves out the stations that may not go, and the answer says which
  (`left_out`); a digest lists them as not read; a rule in words or a keyword check about such a
  station runs on the built-in model, or not at all when there is none.

Each answer keeps where it was made, as it was then: an answer to a question, a summary (its
foot says "answered on another computer of yours by …", "answered online by …" or "answered in a
model program on this Mac by …"), and an alert a model raised or checked. Changing where the assistant runs later
doesn't rewrite them. For programs they carry `place` (`built_in`, `this_mac`, `own_computer`
or `online`), `place_words` and `leaves`, never an address.

`--mine` marks another computer as yours: it is accepted only for an address on your own
network (like `192.168.1.20`, `10.0.0.5`, `fd00::5` or a name ending `.local`), and it changes
only how the source is named ("a model program you run" rather than "online"), never what is
sent. A source you set as `online` is online even at an address on this Mac (a program passing
requests on).

A model that a program on this Mac runs elsewhere is online too. Ollama's cloud models are: a
name ending `:cloud` or `-cloud`, or a model Ollama's own list (`/api/tags`) marks as remote.
An Ollama model counts as online until that list confirms it runs here, so a model it doesn't
list, or a list that can't be read, keeps it online, and the status says it couldn't confirm
the model runs on this Mac. Only Ollama on this Mac is asked. Other programs don't say whether
a model runs elsewhere, so if yours passes requests on to an online service, set it as
`--source online`.

If you switch while a job waits, or turn a kind of radio off, a prompt already made isn't sent
under the new setting: the built-in model answers it, or it isn't answered.

The answer of a question or a digest says where its model ran (`where`: `built_in`, `program`
or `online`), and the page's status carries the same in brief (`jobs`), which the header's mark
reads.

**When it fails** (it can't be reached, refuses the key, answers nothing readable), the job
runs on the built-in model when there is one, the status says so and why, and the outside
source is tried again a minute later. With `--fallback none`, or no built-in model, the job
says plainly that it isn't running. Until the [terms of use](TERMS.md) are accepted nothing is
sent to another computer or an online service (a program on this Mac is asked as the built-in
model is).

**Safety.** An `http://` address is for this Mac, or another computer at an address on your own
network when you say so (`--plain-http`; anyone on that network can read what is sent, and no
key goes with it); anything else needs `https://`, and its certificate is checked against the
system's. Redirects aren't followed, plain http never goes through a proxy (https may go
through the system's), every answer is read in bounded pieces up to a bounded size and given up
on after ten minutes in all, and what comes back is treated as untrusted text: a model's
thinking is dropped, and the checks that judge a built-in model's answers judge it too. An
error never repeats the key, nor any piece of it.

## Languages measured

Portuguese stations (pt-PT) and world news stations in several languages, translated into
English and other languages.
- **ASR:** Parakeet v3 (fastest), Whisper large-v3-turbo for the languages Parakeet lacks
- **Translation, continuous and for alerts:** Qwen3.5 9B
- **Spoken alerts:** `say` voices
