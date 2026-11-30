# SPDX-License-Identifier: Apache-2.0
"""Memory of a speech model over many utterances: the standing check that MLX's cache stays
bounded (docs/MEASUREMENTS.md, *How the speech-clip memory check is run*).

    uv run python scripts/memory_check.py parakeet-tdt-0.6b-v3
    WAVESCRIBE_MLX_CACHE_GB=default uv run python scripts/memory_check.py parakeet-tdt-0.6b-v3

It transcribes synthetic speech clips back to back through Wavescribe's own loader and prints
MLX's arrays in use, its cache and its peak, and the process footprint, every ``--every`` clips.
Run it once with MLX's default limit and once with Wavescribe's to compare; with the limit, the
footprint should level off after the first few dozen clips. Tones hide the growth: the decoder
has almost nothing to do on them, so the clips are speech.

The clips are made on first use with macOS ``say``, written to files in ``--clips`` (never
played), in English, Spanish and German, about 1-20 s long, in shuffled order. They are
synthetic, so they may be kept, but they belong in a scratch folder, not the repository. macOS
only.
"""

from __future__ import annotations

import argparse
import random
import subprocess
import sys
import tempfile
import time
import wave
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np

TEXTS = {
    "en": "Good afternoon, it is five o'clock and here is the news. The weather for tomorrow is "
    "mostly dry along the coast with a moderate wind from the north west. Temperatures will stay "
    "between twelve and twenty two degrees. Traffic on the main bridge is slow because of road "
    "works. The council has announced that the market will open early on Saturday. Water supply "
    "in the old town will be interrupted between nine and eleven in the morning. The train to the "
    "airport is running about ten minutes late this evening. Schools will reopen on Monday after "
    "the holiday. The museum has extended its opening hours for the summer season. A new bus line "
    "will connect the hospital with the station.",
    "es": "Buenas tardes, son las cinco y estas son las noticias. El tiempo para mañana será seco "
    "en la costa con viento moderado del noroeste. Las temperaturas estarán entre doce y veintidós "
    "grados. El tráfico en el puente principal es lento por las obras. El ayuntamiento ha "
    "anunciado que el mercado abrirá temprano el sábado. El tren al aeropuerto lleva unos diez "
    "minutos de retraso esta tarde. Los colegios abrirán de nuevo el lunes después de las fiestas.",
    "de": "Guten Tag, es ist fünf Uhr, hier sind die Nachrichten. Das Wetter für morgen bleibt an "
    "der Küste meist trocken bei mäßigem Wind aus Nordwest. Die Temperaturen liegen zwischen zwölf "
    "und zweiundzwanzig Grad. Auf der großen Brücke staut sich der Verkehr wegen Bauarbeiten. Die "
    "Stadt hat angekündigt, dass der Markt am Samstag früher öffnet. Der Zug zum Flughafen hat "
    "heute Abend etwa zehn Minuten Verspätung.",
}
# Ordinary speaking voices that come with macOS (not the novelty ones that sing or bubble).
VOICES = {
    "en": ["Daniel (English (UK))", "Karen", "Flo (English (US))", "Samantha", "Moira"],
    "es": ["Eddy (Spanish (Spain))", "Flo (Spanish (Spain))", "Monica", "Paulina"],
    "de": ["Anna (German (Germany))", "Eddy (German (Germany))", "Flo (German (Germany))"],
}
WORDS_PER_S = 2.4
ORDER = "order.tsv"


def voices() -> dict[str, list[str]]:
    """The voices of VOICES that are installed, by language; a language with none is left out."""
    out = subprocess.run(["say", "-v", "?"], capture_output=True, text=True, check=True).stdout
    installed = {line.partition("#")[0].rstrip().rpartition(" ")[0].strip()
                 for line in out.splitlines()}  # fmt: skip
    found = {lang: [v for v in names if v in installed] for lang, names in VOICES.items()}
    return {lang: names for lang, names in found.items() if names}


def make_clips(folder: Path, count: int) -> None:
    """``count`` clips spread evenly over about 1-20 s, with ``say -o`` (written, never played)."""
    folder.mkdir(parents=True, exist_ok=True)
    found = voices()
    if not found:
        sys.exit("no English, Spanish or German voice is installed for `say`")
    rng = random.Random(7)
    plan = []
    for i in range(count):
        lang = sorted(found)[i % len(found)]
        voice = found[lang][(i // len(found)) % len(found[lang])]
        words = TEXTS[lang].split() * 3
        n = max(2, round((1 + 18 * i / max(1, count - 1)) * WORDS_PER_S))
        start = rng.randrange(0, len(words) - n)
        plan.append((f"clip{i:03d}.wav", lang, voice, " ".join(words[start : start + n])))
    rng.shuffle(plan)

    def say(item: tuple[str, str, str, str]) -> str:
        name, lang, voice, text = item
        path = folder / name
        subprocess.run(["say", "-v", voice, "--data-format=LEI16@16000", "-o", str(path), text],
                       check=True)  # fmt: skip
        with wave.open(str(path)) as w:
            return f"{name}\t{lang}\t{w.getnframes() / w.getframerate():.2f}"

    with ThreadPoolExecutor(6) as pool:
        (folder / ORDER).write_text("\n".join(pool.map(say, plan)) + "\n")


def read_clips(folder: Path) -> list[tuple[np.ndarray, str]]:
    clips = []
    for line in (folder / ORDER).read_text().splitlines():
        name, lang, _ = line.split("\t")
        with wave.open(str(folder / name)) as w:
            pcm = np.frombuffer(w.readframes(w.getnframes()), dtype="<i2")
        clips.append((pcm.astype(np.float32) / 32768, lang))
    return clips


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("model", help="a speech model's id (wavescribe models list)")
    scratch = Path(tempfile.gettempdir()) / "wavescribe-memory-clips"
    parser.add_argument(
        "--clips", type=Path, default=scratch, help="where clips are made and read (%(default)s)"
    )
    parser.add_argument("--count", type=int, default=120, help="clips to make (default 120)")
    parser.add_argument("--passes", type=int, default=1, help="times through them (default 1)")
    parser.add_argument("--every", type=int, default=10, help="report every N clips (default 10)")
    args = parser.parse_args()
    if sys.platform != "darwin":
        sys.exit("macOS only: the clips are made with `say` and the models run on MLX")

    from wavescribe import mlxmem
    from wavescribe.asr import load_transcriber
    from wavescribe.registry import ModelRegistry
    from wavescribe.system import ResourceMonitor, process_memory

    if not (args.clips / ORDER).exists():
        print(f"making {args.count} clips in {args.clips} …", flush=True)
        make_clips(args.clips, args.count)
    clips = read_clips(args.clips)
    lengths = sorted(len(pcm) / 16_000 for pcm, _ in clips)
    print(f"{len(clips)} clips, {lengths[0]:.1f}-{lengths[-1]:.1f} s, median "
          f"{lengths[len(lengths) // 2]:.1f} s")  # fmt: skip

    registry = ModelRegistry.load()
    entry = registry.get(args.model)
    path = registry.local_path(entry)
    if path is None:
        sys.exit(f"{args.model} isn't downloaded: wavescribe models fetch {args.model}")
    limit = mlxmem.cache_limit_gb()
    print(f"cache limit: {'MLX default' if limit is None else f'{limit:g} GB'}")
    monitor = ResourceMonitor(Path(tempfile.mkdtemp()))
    rows: list[dict] = []

    def report(what: str) -> None:
        m = process_memory(monitor.snapshot()["process"])
        rows.append(m)
        over = f"  (over the {m['budget_gb']:g} GB budget)" if m["over_budget"] else ""
        print(f"{what:<16} active {m['mlx_active_gb']:5.1f}  cache {m['mlx_cache_gb']:5.1f}  "
              f"peak {m['mlx_peak_gb']:5.1f} | footprint {m['footprint_gb']:5.1f}  "
              f"peak {m['peak_footprint_gb']:5.1f} GB{over}", flush=True)  # fmt: skip

    started = time.perf_counter()
    model = load_transcriber(entry, path)
    mlxmem.clear_cache()  # as the pipeline does after a load
    print(f"loaded in {time.perf_counter() - started:.1f} s")
    report("after the load")
    done = 0
    for _ in range(args.passes):
        for pcm, lang in clips:
            model.transcribe(pcm, lang)
            done += 1
            if done % args.every == 0:
                report(f"clip {done}")
    if len(rows) < 3:
        return
    first, half, last = rows[1], rows[len(rows) // 2], rows[-1]
    print(
        f"footprint {first['footprint_gb']:g} GB after {args.every} clips, "
        f"{half['footprint_gb']:g} GB halfway, {last['footprint_gb']:g} GB at the end; "
        f"in use {first['mlx_active_gb']:g} -> {last['mlx_active_gb']:g} GB "
        "(growing in use would be arrays held somewhere, which no limit fixes)"
    )


if __name__ == "__main__":
    main()
