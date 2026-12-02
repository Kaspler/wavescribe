// A finished stretch of a look around, as it was swept: the strongest level each frequency
// reached, on the dial's dark band, a tick for each signal found and the names stations sent.
// Pointing reads a frequency out on its own line above the plot (its height kept, so nothing
// moves and nothing is drawn over the names); a click shows it (`onPick`), as choosing it on the
// dial does.
// Drawn again only when what it shows changes.
import { useEffect, useMemo, useRef, useState } from "react";
import type { LookFind, Spectrum } from "./look";
import { fmtMhz } from "./words";

/** Whether this screen points (a mouse) rather than taps. */
const HOVER = () => typeof matchMedia === "function" && matchMedia("(hover: hover)").matches;

/** About six round frequencies across the stretch. */
const STEPS = [0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2, 5, 10, 25, 50, 100, 250, 500];

export function StretchSpectrum({
  spectrum,
  finds,
  onPick,
}: {
  spectrum: Spectrum;
  finds: LookFind[];
  onPick?: (mhz: number) => void;
}) {
  const canvas = useRef<HTMLCanvasElement>(null);
  const [at, setAt] = useState<{ x: number; find: LookFind | null; mhz: number } | null>(null);
  const { start_mhz: a, stop_mhz: b, db } = spectrum;
  // the levels shown: from just under the floor to just over the strongest
  const [lo, hi] = useMemo(() => {
    const s = [...db].sort((p, q) => p - q);
    return [s[Math.floor(s.length * 0.02)] - 3, s[s.length - 1] + 4];
  }, [db]);
  const shown = useMemo(
    () => finds.filter((f) => !f.spur && f.mhz >= a && f.mhz <= b),
    [finds, a, b],
  );
  useEffect(() => {
    const c = canvas.current;
    if (!c) return;
    const css = getComputedStyle(c);
    const tok = (n: string) => css.getPropertyValue(n).trim() || "#888";
    const dpr = window.devicePixelRatio || 1;
    const W = (c.width = Math.round(c.clientWidth * dpr)),
      H = (c.height = Math.round(c.clientHeight * dpr));
    const g = c.getContext("2d");
    if (!g || W <= 0 || H <= 0) return;
    const x = (mhz: number) => ((mhz - a) / (b - a)) * W;
    const y = (v: number) =>
      H - 16 * dpr - ((Math.min(hi, Math.max(lo, v)) - lo) / (hi - lo)) * (H - 40 * dpr);
    g.clearRect(0, 0, W, H);
    g.font = `${10 * dpr}px ${tok("--mono")}`;
    g.lineWidth = dpr;
    const step = STEPS.find((s) => (b - a) / s <= 6) ?? 1000;
    for (let f = Math.ceil(a / step) * step; f <= b; f += step) {
      g.strokeStyle = tok("--band-tick");
      g.beginPath();
      g.moveTo(x(f), 22 * dpr);
      g.lineTo(x(f), H - 14 * dpr);
      g.stroke();
      g.fillStyle = tok("--band-ink-2");
      g.fillText(`${+f.toFixed(3)}`, x(f) + 3 * dpr, H - 3 * dpr);
    }
    g.strokeStyle = tok("--band-ink");
    g.lineWidth = 1.25 * dpr;
    g.lineJoin = "round";
    g.beginPath();
    db.forEach((v, i) => {
      const px = (i / (db.length - 1)) * W;
      if (i) g.lineTo(px, y(v));
      else g.moveTo(px, y(v));
    });
    g.stroke();
    let last = -Infinity;
    for (const f of shown) {
      const px = x(f.mhz);
      g.fillStyle = tok("--band-ink-2");
      g.fillRect(px - dpr / 2, 4 * dpr, dpr, 7 * dpr);
      const name = f.rds?.ps?.trim();
      if (name && px - last > 64 * dpr) {
        g.fillStyle = tok("--band-ink");
        g.fillText(name, Math.min(W - 60 * dpr, px + 3 * dpr), 18 * dpr);
        last = px;
      }
    }
    if (at) {
      g.fillStyle = tok("--accent");
      g.fillRect(at.x * dpr - dpr / 2, 0, dpr, H);
    }
  }, [a, b, db, lo, hi, shown, at]);
  const point = (e: React.PointerEvent<HTMLCanvasElement>) => {
    const r = e.currentTarget.getBoundingClientRect(),
      px = e.clientX - r.left;
    const near = shown.reduce<{ f: LookFind; d: number } | null>((best, f) => {
      const d = Math.abs(((f.mhz - a) / (b - a)) * r.width - px);
      return d <= 8 && (!best || d < best.d) ? { f, d } : best;
    }, null);
    const mhz = near ? near.f.mhz : a + (px / r.width) * (b - a);
    setAt({ x: near ? ((near.f.mhz - a) / (b - a)) * r.width : px, find: near?.f ?? null, mhz });
  };
  // a mouse clicks to see what it points at; a finger's first tap on a peak reads it, the next
  // tap on the same one shows it
  const kind = useRef("mouse"),
    tapped = useRef<number | null>(null);
  const pick = () => {
    if (!at || !onPick) return;
    if (kind.current !== "mouse") {
      const was = tapped.current;
      tapped.current = at.mhz;
      if (was == null || Math.abs(was - at.mhz) > 1e-6) return;
    }
    onPick(at.mhz);
  };
  const f = at?.find;
  return (
    <figure className="rd-spec">
      <p className={`rd-spec-read${at ? "" : " is-idle"}`}>
        {at
          ? f
            ? `${fmtMhz(f.mhz, f.mode)} MHz${f.rds?.ps ? ` · ${f.rds.ps}` : ""} · ${f.snr_db.toFixed(0)} dB above the noise`
            : `${fmtMhz(at.mhz, null)} MHz`
          : HOVER()
            ? "Point at a peak to read it."
            : `Tap a peak to read it${onPick ? ", and again to see it" : ""}.`}
      </p>
      <canvas
        ref={canvas}
        className="rd-spec-c"
        role="img"
        aria-label={`The stretch from ${fmtMhz(a, null)} to ${fmtMhz(b, null)} MHz as it was swept, with ${shown.length} ${shown.length === 1 ? "signal" : "signals"} found`}
        onPointerMove={point}
        onPointerDown={(e) => {
          kind.current = e.pointerType;
          point(e);
        }}
        onPointerLeave={(e) => {
          if (e.pointerType === "mouse") setAt(null);
        }}
        onClick={pick}
        style={onPick ? { cursor: "pointer" } : undefined}
      />
      <figcaption className="rd-hint">
        Peaks are signals. The line is the strongest each frequency reached while it was swept.
        {onPick && HOVER() ? " Click one to see it." : ""}
      </figcaption>
    </figure>
  );
}
