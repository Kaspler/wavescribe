# Measurements

Dated results behind the decisions in [ARCHITECTURE.md](ARCHITECTURE.md) and the model choices in
[MODELS.md](MODELS.md). Unless a result says otherwise, it was measured on a MacBook Pro with an
M1 Max and 64 GB of memory. Logs come from `data/logs/wavescribe.jsonl`. Reception on air is in
[HARDWARE.md](HARDWARE.md#what-a-first-scan-finds).

**Not measured: the Whisper re-check of lines heard in another language** (`asr/recheck.py`).
There are no figures here for the time one re-check takes (language ID only when Whisper hears
another language, language ID plus a transcription when it hears the station's), the time to
load Whisper at start, its memory on its own (with Parakeet and Qwen3.5 beside it, below), or
its share of the GPU (`asr_busy`) at the rate lines are flagged, which was 12 of 101 transcripts
on talk radio, lyrics included.

**2026-11-29, the speech and translation models loaded together.** Measured as `serve` loads
them, in one process: the speech models loaded and run in one thread, Qwen3.5-9B (4-bit) in
another, each load with MLX's cache cleared before and after, the cache held to 1 GB, and every
model kept loaded until the work ended. Then 60 synthetic speech clips (the speech-clip check's,
made with `say -o`, never played) were transcribed and each one translated; with Parakeet, every
8th clip was also re-checked by Whisper large-v3 turbo (language ID, then a transcription), about
the rate lines were flagged on talk radio. The footprint was read every 0.25 s; "working" is its
median from the first tenth of the work to the end (10th to 90th percentile in brackets), "peak"
the process's highest. Three runs of each, each in a new process; other programs were using the
GPU.

| Loaded together | Working | Peak | MLX arrays in use | Peak while loading |
|---|---|---|---|---|
| Parakeet-TDT-0.6B-v3, Whisper large-v3 turbo (re-checks), Qwen3.5-9B | 8.5 GB (8.1–9.4) in each run | 9.9, 10.1, 9.9 GB | 7.4 GB | 8.0–8.1 GB |
| Whisper large-v3 turbo (as the speech model), Qwen3.5-9B | 7.3 GB (6.9–8.0) in each run | 8.4 GB in each run | 6.2 GB | 6.8–6.9 GB |

The peaks came while a translation and a transcription or re-check ran at once, not during the
loads. MLX's cache stayed at or under its 1 GB limit throughout. Loads took 0.6–1.0 s for
Parakeet, 1.9–3.0 s for Whisper and 1.5–2.6 s for Qwen3.5 with their files already in the
system's file cache (a first load from disk is slower). A Mac with 16 GB keeps 10 GB for models
(`WAVESCRIBE_MEMORY_GB=16`): the three together are under it while they work and at it at their
peak (10.1 GB, the whole process); Whisper and Qwen3.5 without Parakeet stay under it.

**2026-11-29, a look over the FM band, on the air.** An RTL-SDR Blog V4L with an indoor whip.
The sweeps took 3.1–3.8 s for 10 hops, as the look's estimate counts them. Naming each cluster
of FM stations took 12.5 s, which is the cap, because nearly every cluster held a station that
sent no RDS or was too weak to read. So the estimate counts 12.5 s a cluster; at 8.5 s a
cluster, that look ran a minute past "a few seconds left".

**2026-11-28, what the ear reads: level and hiss.** Two checks on the air with an RTL-SDR Blog
V4L, an indoor whip and 20 dB gain. The ear's level is the highest bin near the frequency over
the window's floor, from the mean of the last second of the waterfall:

| | First check | Second check |
|---|---|---|
| Strong station | 23.8 dB | 19.8 dB (18.7–21.5) |
| Weak station | 15.0 dB | 15.2 dB (90 % of reads under 16.7) |
| Empty frequency | −0.5 dB | −0.2 dB |

Hence `noise` under 6 dB and `clear` from 18. On the second check the hiss measure, over 2 s
windows (`hiss_db`: the quietest tenth of the 6–7.5 kHz band in 64 ms pieces, over the median
power), read:
- −36.8 to −23.0 dB for the strong station;
- −22.4 to −15.3 for the weak one;
- about −12 for the empty frequency.

So in wide FM, `weak` also needs hissy audio: on from −21 dB, off under −24.

**2026-11-28, broadcast FM heard through hiss (the `weak` flag).** A synthetic English news
script (TTS, about 30 s, then 3 s of silence, looped for 3 minutes) sent as broadcast FM at a
given carrier-to-noise ratio (CNR) over the noise of an RTL-SDR, demodulated by
`SdrChannelSource`, then the serve front end utterance by utterance (Silero VAD, YAMNet, Parakeet
v3, the ASR checks), with `hearing.hiss_db` of each utterance; the clean script, looped the same
way, for comparison. Every utterance passed the gate and the checks, so every one was stored:

| Audio | Lines stored | Flagged `weak` | `hiss_db` min / median / max |
|---|---|---|---|
| Clean script | 12 | 0 | −55.0 / −52.9 / −50.4 |
| CNR −5 dB | 0 | 0 | — (no speech found) |
| CNR −3 dB | 18 | 18 | −12.6 / −12.4 / −11.6 |
| CNR −2 dB | 17 | 17 | −13.0 / −12.6 / −12.4 |
| CNR −1 dB | 17 | 17 | −13.7 / −13.2 / −12.5 |
| CNR 0 dB | 17 | 17 | −14.6 / −13.9 / −13.2 |
| CNR 5 dB | 14 | 0 | −30.0 / −28.7 / −24.4 |
| CNR 10 dB | 12 | 0 | −41.2 / −40.3 / −39.7 |

From −3 to −1 dB the lines are plausible sentences with the wrong words ("In the prison, the
water company first surprised will be restored by tomorrow law."); at 0 dB they are mostly
right, but "avoid unnecessary journeys" still came out as "avoid unnecessary burning" in 2 of 6
bulletins. Four synthetic English keyword rules through the real `Alerter` (`alerts replay`'s
code): two on words the script says (critical, high) and two on words only the garbled lines made
up ("burning", "prison"; critical, high). Before the flag, −2 dB raised two critical and two
high alerts and 0 dB two critical (one of them a fire nobody mentioned) and one high; with it,
every alert from −3 to 0 dB is low, and the clean script, 5 dB and 10 dB raise exactly what
they did (one critical; at 5 dB also one high). `hiss_db` costs about 1 ms on a 20 s utterance.

**2026-11-27/28, alerts on held-out stations: 14.7 h.** Six all-news internet streams that no
rule or word list was ever tuned on (two in Brazilian Portuguese, one each in English, French,
Polish and Spanish), transcribed only, with the shipped example alerts file and nothing spoken or
sounded: 88 station-hours, 23,797 lines.

| Metric | Result |
|---|---|
| Medium, high, critical | 0: nothing notified or spoke |
| Low | 41, all logged only; `alerts replay` gives the same 41 |
| Stations gone silent | 0 |
| Low, judged | 14 on the topic (an event of that kind happening now, anywhere), 27 another sense of the word: 1.4 low a station-hour on the Portuguese stations, 0.9 of them false |

- **Only Portuguese could alert.** The shipped keyword pack is Portuguese, so every one of the
  41 is on the two Portuguese stations; the zero on the other four says nothing about alerts in
  those languages. The pack is written for European Portuguese, and Brazilian usage differs, so
  these two stations stand in for it.
- **What the false ones were:** a company name written with a hyphen matching its two words
  apart (4), a word matching another with the same stem (2), "supply" in the fuel sense (6),
  "evacuate" in the bodily sense (2), and a programme broadcast again later, alerting a second
  time (6).
- **After the fixes these led to** (hyphenated terms match only joined, "torneira" exact, a
  line said again within a day folds into its low alert): the same replay gives 32 low, 14 on
  the topic and 18 another sense. No on-topic alert was lost; each repeat folded into the alert
  of the same story.
- **What it doesn't show:** recall. Nothing on these stations was an emergency in the area, so
  this measures only what alerts when nothing is wrong.

**2026-11-28, MLX's cache of freed buffers.** MLX 0.32.4 keeps the buffers it frees, to hand
out again, up to its cache limit, which by default is its memory limit: 60.8 GB here. Each model
was loaded alone in a script through Wavescribe's own backend class and fed 120 synthetic speech
clips made with `say` (English, Spanish and German voices, 0.9–18.9 s, median 8.5 s, in shuffled
order), back to back. GB below are MLX's arrays in use, its cache and the process footprint;
"peak" is the footprint's highest. Other programs were using the GPU, so times are rough.
- **Parakeet-TDT-0.6B-v3 with MLX's default:** after the load 1.2 GB in use and 1.0–3.3 GB
  cached (the float32 weights cast to bfloat16; it differed from run to run). Then the cache
  grew with every clip: 4.2 GB after 10 clips, 6.8 after 30, 9.8 after 60, 13.0 after 100 and
  13.7 after 120, for a footprint of 15.1 GB. It stopped only when the same 120 clips came round
  again, so live speech, whose lengths never repeat, would keep it climbing. In use stayed at
  1.21 GB throughout: nothing in the transcriber holds on to arrays.
- **The same with the cache held to 1 GB:** 1.0 GB cached and a footprint of 2.36 GB from the
  10th clip to the 240th, at the same speed (0.016 of real time either way); the footprint's
  peak was 3.6 GB. MLX trims the cache at its next allocation, and a transcription makes plenty,
  so the limit holds by itself. Earlier tone clips, which give the decoder almost nothing to do,
  had grown the cache to only 1.5 GB at 20 s: speech is what fills it. On those, clips of 2, 5,
  10, 20 and 30 s took 64, 57, 93, 182 and 234 ms without a limit, 75, 65, 110, 189 and 243 ms at
  1 GB, and 176, 154, 246, 392 and 620 ms with no cache at all (0).
- **Whisper large-v3 turbo** (mlx-audio 0.6.5) on the same clips: 1.51 GB in use and 0.01 GB
  cached throughout, a footprint of 2.4–2.6 GB (1.7 GB a second after the last clip), its peak
  3.2 GB, the same with and without the limit: mlx-audio clears the cache as it decodes.
- **Qwen3.5-9B** (4-bit, mlx-lm 0.32.2) **loading on top of the warm Parakeet**, then translating
  40 more clips as they were transcribed:

  | | Speech path warm | Peak while Qwen3.5 loads | Peak at its first translation | Speech and translation |
  |---|---|---|---|---|
  | MLX's default, nothing cleared | 15.7 GB | 19.9 GB | 20.1 GB | 6.6 GB, peak 8.2 GB |
  | Held to 1 GB | 2.3 GB | 7.4 GB | 7.8 GB | 6.6 GB, peak 7.9 GB |
  | Held to 1 GB, cleared before the load | 2.4 GB, 1.4 GB once cleared | 6.6 GB | 6.9 GB | 6.6 GB, peak 7.9 GB |

  Once Qwen3.5 has generated, the cache stays near 0.1 GB whatever the limit: mlx-lm clears it
  as it generates. Qwen3.5 alone takes 4.7 GB in use.
- **Against the estimate under Settings → Languages** (`catalog/models.py`, `need_gb`):
  Parakeet 2.8 GB (measured 2.4 GB steady, 3.6 GB at its peak), Qwen3.5 7.4 GB, the two together
  10.2 GB
  (measured 6.6 GB steady, 7.9 GB at the peak). With the limit, both come in under the estimate,
  and both fit the 10 GB budget a 16 GB Mac has (`WAVESCRIBE_MEMORY_GB=16`); without it, speech
  alone outgrew that budget after 50 clips, about 7 minutes of speech.

So Wavescribe holds the cache to 1 GB (`mlxmem.py`) and clears it before and after every model
load.

**How the speech-clip memory check is run.** It is the standing check that MLX's cache stays
bounded: `scripts/memory_check.py`, on macOS.
- **Clips:** synthetic speech that `say` writes to files (`say -o`, never played), in languages
  the model transcribes (English, Spanish and German), about 1–20 s long and in shuffled order,
  so that utterance after utterance has a new length. Tones hide the growth: they give the
  decoder almost nothing to do. The clips go to a scratch folder (`--clips`), never into the
  repository.
- **Run:** at least 100 clips back to back (120 by default), once with MLX's default limit and
  once with Wavescribe's, for each speech model the server keeps loaded:
  `WAVESCRIBE_MLX_CACHE_GB=default uv run python scripts/memory_check.py parakeet-tdt-0.6b-v3`,
  then the same without the variable, and again for `whisper-large-v3-turbo`.
- **Read:** active, cache, peak and footprint, printed every 10 clips. With the limit the
  footprint levels off near the model's own size plus the limit (2.4 GB for Parakeet, from the
  10th clip to the 120th, against 14.1 GB and climbing without it). Arrays in use that grow
  would be held somewhere, which no limit fixes. With `WAVESCRIBE_MEMORY_GB=16` each line also
  says when the footprint is over a 16 GB Mac's budget.

**How the capacity is measured.** `[[measured_capacity]]` in the models registry says how many
stations one kind of Mac writes at once, and how many of them it translates too. The plan after a
look around reads it (`App.capacity`), and on a Mac that wasn't measured it caps nothing, and
its words leave capacity out. The numbers come from `scripts/capacity.py`, run against a `serve` that is already running
(from a terminal or the app).
- **Setup:** a home of its own, with the models a release uses loaded, and talk stations in
  several languages: any radio stations the receivers write first, then internet streams.
  Nothing else runs on the Mac meanwhile: no test suite, no soak, no other Wavescribe. The
  script changes only which of those stations run and what each translates into, and it puts
  both back at the end.
- **Writing:** 2 stations, then 4, 6 and so on, none translated. Each step settles for 3 minutes,
  then is sampled every 15 s for 10 minutes. A station that doesn't connect within a minute is
  left out, and the next one is taken.
- **Translating:** with the most stations that kept up all running, 1, 2 and so on of them
  translate into one language (`--into`), passing over the stations already in it.
- **A second run** of one part: `--write-at-least N` (or `--write-max N`) skips writing and
  carries an earlier run's result; `--translate-from K` starts translating at K stations.
- **Keeping up:**
  - the server's own load reads `ok` in at least 95 % of samples and never `overloaded`;
  - no speech was lost to load (`dropped_why`: a full queue, or speech too late to write);
  - the slowest station's text came within 5 s of the segmenter handing its speech over, at the
    95th percentile (`wait_p95`: the queue and recognition, the part that grows with load);
  - the speech queue didn't grow.

  A step that translates must also have no line lost to load, no station's translation
  giving way, translations within 60 s at the 95th percentile, and a translation queue that
  didn't grow. A phase stops at the first step that doesn't keep up. Work dropped for other
  reasons, such as a reply that wasn't a translation or a model that raised, is counted on its
  own in `steps.json` and judges nothing. From the end of speech to its text is recorded and
  judges nothing either: long speech is handed over only at a pause, or split at 20 s at its
  latest short pause (never before 5 s), so its text comes up to 15 s after its words at any
  load.
- **Read:**
  - `write_max` is the most stations that kept up before a step that didn't, and
    `translate_max` the most translated.
  - Where every step tried kept up, `write_at_least` or `translate_at_least` stands in its
    place: not measured higher, it caps nothing.
  - The results folder holds every sample (`samples.csv`), every step's verdict and why
    (`steps.json`), and the block for the registry (`capacity.toml`).
  - Talk sets the load: music is dropped before speech recognition. So the stations are talk
    stations, measured in the daytime, when they talk.

**2026-11-26, Ask on the real store** (Qwen3.5-9B 4-bit, M1 Max; ~20k utterances): the plan
takes 4–6 s (≈1,100 prompt tokens at ~380 tokens/s, ≈90 output tokens at ~60 tokens/s), the
search under 0.1 s, the answer 1–6 s depending on the excerpts (≈2,000 prompt tokens for 40
translated excerpts). Whole answers in 5–11 s. With `serve` also translating, the
two compete for the GPU: generation fell to 22–28 tokens/s in a side test that loaded a second
copy of the model.

**2026-11-26, NFM, AM and RDS on synthetic signals:** the NFM
squelch opens at 4–5 dB in-channel SNR in both 12.5 and 25 kHz channels and is silent within
17 ms of the carrier ending; audio from 300 to 3000 Hz follows the 750 µs de-emphasis within
+0/−2 dB; SINAD at 30 dB SNR is 36.7 dB; CTCSS tones from 67 to 254.1 Hz end up at least 44 dB
under the audio. The DC spike at the dongle's centre holds a squelch open up to 0.55 channel
widths away. RDS decodes 97% of groups at 0 dB SNR in the 4.8 kHz RDS band, half at −5 dB.
About 2% of an M1 Max core per narrowband channel (NFM 2.05%, AM 2.2%).

**2026-11-25, WFM demodulator on synthetic IQ** (2.4 MS/s, 8-bit quantised like an RTL-SDR,
the station 300 kHz off centre, a 1 kHz tone at 50 kHz deviation): SINAD 59 dB with noise 22 dB
below the carrier; a neighbour 20 dB stronger at ±200 or +400 kHz doesn't leak in (SINAD > 85 dB
without noise); output identical however the IQ is chunked; ~6% of one M1 Max core per station.
Portuguese TTS speech, FM-modulated with pre-emphasis and fed through a fake `rtl_sdr`, comes out
of Parakeet and Qwen3.5 intact (`tests/radio/test_sdr_source.py`).

**2026-11-09, two stations for 30 minutes** (Antena 1 + TSF internet streams on the M1 Max:
Parakeet-TDT-0.6B-v3 on MLX, MADLAD-400 3B int8 on 4 CPU threads, beam 2):

| Metric | Result |
|---|---|
| Utterances | 286 (56 min of speech from 2 × 30 min of audio); none dropped, ASR queue never above 0 |
| End of speech → English printed | median 3.6 s, p90 7.1 s, max 15.7 s |
| Falling behind? | No: median latency 3.8 s in the first third, 3.6 s in the last |
| ASR | median 0.30 s per utterance, RTF 0.03; busy 5% of wall time |
| MT | median 2.6 s per utterance; **busy 44% of wall time** |
| Memory | peak RSS 5.4 GB, flat from minute 1 to minute 30 |
| Dropouts | one TLS drop on Antena 1, reconnected after 1 s |

MT is the capacity limit: at ~22% per busy news station, four stations would put MADLAD near 90%,
with no headroom.

**2026-11-09, language-agnostic check.** `config/stations.es.example.toml` (RNE Radio 5, es-ES)
ran through the same code with no changes: Parakeet transcribed Spanish and MADLAD translated it
to English.

**2026-11-10, ASR bake-off on European Portuguese.** `scripts/bakeoff.py` (then the `bakeoff`
command) on 30 min of
Antena 1 + TSF recorded locally (not committed): 156 utterances, 27.8 min of speech, cut with the
live VAD settings. All models on MLX on the M1 Max.

| Model | Speed | Language hint | Into English | Repetition loops | Empty | Agreement with Whisper large-v3 |
|---|---|---|---|---|---|---|
| Parakeet-TDT-0.6B-v3 | **63× real time** (RTF 0.016) | no | **5** | 0 | 3 | 12.4% apart |
| Whisper large-v3-turbo | 18× (0.055) | yes | 1 | 0 | 0 | 5.7% apart |
| Whisper large-v3 | 11× (0.093) | yes | 2 | 0 | 3 | — |
| Nemotron 3.5 streaming 0.6B | 15× (0.067) | yes (`pt-PT`) | 1 | 0 | 14 | 15.6% apart |
| Qwen3-ASR 1.7B (8-bit) | 10× (0.097) | auto | 4 | **1** (78 s, 24k chars) | 2 | 15.4% apart (excluding the loop) |
| Voxtral Mini 4B Realtime (fp16) | **0.9× (slower than real time)** | auto | — | — | — | stopped after 50 utterances |

- **No word error rate.** That needs reference transcripts corrected by a Portuguese speaker (`*.ref-template.txt` from the bake-off). Agreement between models is not accuracy.
- **Parakeet's failure mode is the dangerous one.** On 5 of 156 utterances it answers in English, producing garbage such as "nuclear sabotage" for a sentence about cured ham, and *sabotagem* is in the Portuguese keyword pack. It can't be given a language hint. Parakeet is the default for speed and power (GPU 5% busy for two stations); how its accuracy compares with the others' wasn't measured. The ASR checks flag text that isn't in the station's language, and flagged text never raises an alert above `low`. A flagged line is re-checked by Whisper large-v3-turbo, which accepts a hint and drifted least, when it is installed (`asr/recheck.py`; its cost wasn't measured, as the top of this page says).
- **LLM-style ASR decoders can loop.** Qwen3-ASR repeated "há há há…" for 78 s on one utterance. Any such model needs an output cap tied to the audio length, plus the repeated-n-gram filter.
- **Nemotron is conservative.** Its 14 empty outputs are mostly jingles and fragments that the others turned into junk ("Yeah.", "Wolf."), plus a few short real phrases.
- **Voxtral is slower than real time** through mlx-audio at fp16.

**2026-11-10, translation: MADLAD-400 vs Qwen3.5.** The same 30 live pt-PT transcripts, then a
4-minute live two-station run with each:

| | MADLAD-400 3B int8 (CPU, 4 threads, beam 2) | Qwen3.5-9B 4-bit (GPU, mlx-lm, greedy) |
|---|---|---|
| Per utterance (median / p90) | 2.9 s / 4.6 s | **1.3 s / 1.9 s** |
| Live, end of speech → English (median / p90) | 3.6 s / 7.1 s | **1.7 s / 3.2 s** |
| Translation busy, two stations | 44% | **15%** |
| ASR time per utterance while translating | 0.30 s | 0.22 s (no contention) |
| Peak RSS | 5.4 GB | 5.8 GB |
| Into Ukrainian | **invents content** | correct, once the prompt names the language |

Qwen3.5's English is usually more natural, and it repairs ASR errors ("Estrela Amadoura" →
"Estrela Amadora"; a garbled "contradions for baralhar" → "contradicts attempts to confuse"). It
slips too: one duplicated word, an untranslated *duende*, and "at the bottom" for *no fundo*,
where MADLAD's "deep down" was right. **The prompt must name languages.** Asked for "uk", Qwen
answered in English (UK as in United Kingdom), so `language_name()` takes English names from
CLDR via Babel. **Default:** Qwen3.5-9B is the default translator; MADLAD stays in the chain as
the CPU fallback. Power on battery wasn't measured.

**ASR language confusion.** Parakeet v3 picks the language itself and can't be told which one to
use. On TSF it occasionally emitted English for Portuguese speech, and MADLAD then paraphrased
that English into a different English sentence. The ASR checks flag such text
(`lang:en` on a pt-PT station). On 101 real transcripts the flag
caught 12 lines, all genuinely foreign (Spanish and English lyrics, and one Spanish speaker that
Parakeet rendered in English), and no Portuguese.

**2026-11-22/23, soak: four stations, 34 h.** `wavescribe serve` on the M1 Max with the
Antena 1, TSF, Renascença and Observador streams (Silero, YAMNet, Parakeet, Qwen3.5-9B translating
everything to English, log-only alerts), sampled every 10 minutes by `scripts/soak.py` (141
samples; the CSV stays in `data/soak/`).

| Metric | Result |
|---|---|
| Awake | 23.3 h without a break (01:07 → 00:25), then the lid was closed and the Mac slept until 10:37: `caffeinate` prevents idle sleep, not clamshell sleep. Stopped at 34.3 h |
| Memory | footprint 6.57 GB at the start, 6.58 GB at the end; peaks up to 8.5 GB while translating were gone by the next sample. Threads 35–38, open files 88–96: no leak |
| Load | translation busy median 28% (max 48%) for four stations, ASR median 6% (max 14%); translation queue ≤ 3, nothing dropped |
| Disk | store +31 MB a day (text and FTS indexes), so ~11 GB at the 365-day text limit; speech audio ~23 MB an hour, so the 2 GB cap holds ~3.5 days and the 7-day limit never applies |
| Streams | 23 reconnects in 23 h awake, all recovered. Each wake during sleep cost a burst of reconnect attempts (80 in all); all four streams came back on full wake |
| Utterances | 19,463 stored, 3 dropped by the hallucination filter |
| Alerts | 111 under the first rules, 25 of them critical, so they would have been spoken aloud. All false |

- **False alarms.** `alerts replay` reproduced the live run (25 critical in both). Snowball made
  "tornado" match *torna/tornou* ("becomes"), "água" match *águias* (a football nickname) and
  "confinamento" match a tyre brand. "abrigo" was mostly *sem abrigo* (homeless) and *ao abrigo
  de* ("under"). A bare "Proteção Civil" is everyday national news (a new law, a house fire far
  away), and bare "ataque" is football. With `=` terms, weak topics for everyday words and
  `min_mentions`, a replay over everything stored by then (35.6 h: the soak and the test runs
  before it) gave nothing high or critical, and 6 medium (about 4
  silent notifications a day, each a common word next to a broad local place name, or a foreign
  story mentioned twice). Synthetic emergency bulletins (a blackout, a declared calamity,
  boil-water notices) still escalate (`tests/pipeline/test_replay.py`). Keywords won't reach zero
  on talk radio. This run had neither the LLM check on keyword hits (`verify`) nor LLM rules.
- **Running unattended:** the Mac must not sleep with the lid closed (`sudo pmset -a disablesleep 1`,
  or keep the lid open), and the audio cap should grow to ~4 GB if a week of replayable speech
  is wanted.

**2026-11-09, MADLAD-400 first results.** MADLAD-400 3B int8 (CTranslate2, 4 CPU threads, beam
2) translates pt-PT → en well on synthetic and live speech: 2–5 s per 12–19 s utterance (RTF ≈
0.2–0.28 per station). Errors are mostly ASR mishearings carried into the translation. **It must
not be used for Ukrainian as it stands:** translating into it directly produced fluent, invented content at
beam sizes 1, 2 and 4 (a sentence about restoring a town's water came out as an evacuation ending
"by the end of 2014"). Pivoting through English mostly worked, but at beam 2 it answered in the
wrong language. Secondary languages therefore go through the LLM, `models.toml` lists `uk` in
MADLAD's `unsafe_targets`, and every alert translation passes a language check before delivery.
The original bf16 weights (rather than the int8 conversion) are untested.

## What these numbers don't cover

There is no word error rate for any language: that needs reference transcripts corrected by a
native speaker (`scripts/bakeoff.py` writes `*.ref-template.txt` files to fill in, and they are
welcome as contributions). Translation quality is judged from spot checks.
