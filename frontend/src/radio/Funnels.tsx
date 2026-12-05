// The funnels on the Radio map: each lane joined from its right edge (x0) to what it shows on
// the ruler (x1), filled in the receiver's colour, fading towards the lane, its two edges drawn.
import { funnelEdge, funnelPath } from "./scale";

export interface FunnelLane {
  id: string;
  /** The lane's top and height. */
  top: number;
  h: number;
  /** What it shows, as the ruler draws it: its top and height there. */
  to: { top: number; height: number };
}

export function Funnels(p: {
  w: number;
  h: number;
  x0: number;
  x1: number;
  colours: Readonly<Record<string, string>>;
  lanes: readonly FunnelLane[];
}) {
  return (
    <svg className="rd-funnels" aria-hidden="true" width={p.w} height={p.h}>
      <defs>
        {p.lanes.map((it) => {
          const c = p.colours[it.id];
          return (
            <linearGradient key={it.id} id={`rd-fg-${it.id}`} x1="0" x2="1" y1="0" y2="0">
              <stop offset="0" style={{ stopColor: c, stopOpacity: 0.07 }} />
              <stop offset="0.75" style={{ stopColor: c, stopOpacity: 0.22 }} />
              <stop offset="1" style={{ stopColor: c, stopOpacity: 0.5 }} />
            </linearGradient>
          );
        })}
      </defs>
      {p.lanes.map((it) => {
        const c = p.colours[it.id],
          b1 = it.to.top,
          b2 = it.to.top + it.to.height;
        return (
          <g key={it.id}>
            <path
              d={funnelPath(p.x0, p.x1, it.top, it.top + it.h, b1, b2)}
              fill={`url(#rd-fg-${it.id})`}
            />
            <path
              d={funnelEdge(p.x0, p.x1, it.top, b1)}
              style={{ fill: "none", stroke: c, strokeOpacity: 0.55 }}
            />
            <path
              d={funnelEdge(p.x0, p.x1, it.top + it.h, b2)}
              style={{ fill: "none", stroke: c, strokeOpacity: 0.55 }}
            />
          </g>
        );
      })}
    </svg>
  );
}
