"use client";

import React, { useMemo, useState } from "react";

export interface BPPoint { measured_at: string; systolic: number; diastolic: number }

/**
 * Home blood pressure over time: systolic and diastolic as two lines, with the 130/80 reference
 * band marked. Hover a point to read the exact value. Pure SVG, no chart library.
 */
export function BPChart({ points, height = 220 }: { points: BPPoint[]; height?: number }) {
  const [hover, setHover] = useState<number | null>(null);
  const width = 720;
  const pad = { top: 16, right: 16, bottom: 28, left: 40 };
  const sorted = useMemo(() => [...points].sort((a, b) => a.measured_at.localeCompare(b.measured_at)), [points]);

  if (sorted.length === 0) {
    return <div className="flex h-40 items-center justify-center text-sm text-slate-500">No blood pressure readings in this period.</div>;
  }

  const times = sorted.map((p) => new Date(p.measured_at).getTime());
  const t0 = Math.min(...times), t1 = Math.max(...times);
  const lo = Math.min(60, ...sorted.map((p) => p.diastolic)) - 5;
  const hi = Math.max(150, ...sorted.map((p) => p.systolic)) + 5;
  const x = (t: number) => pad.left + (t1 === t0 ? 0.5 : (t - t0) / (t1 - t0)) * (width - pad.left - pad.right);
  const y = (v: number) => pad.top + (1 - (v - lo) / (hi - lo)) * (height - pad.top - pad.bottom);
  const line = (key: "systolic" | "diastolic") => sorted.map((p, i) => `${i ? "L" : "M"}${x(times[i]).toFixed(1)},${y(p[key]).toFixed(1)}`).join(" ");
  const ticks = [lo + 5, 80, 120, 130, hi - 5].filter((v, i, a) => a.indexOf(v) === i && v >= lo && v <= hi).sort((a, b) => a - b);
  const dayTicks = sorted.length > 1 ? [0, Math.floor(sorted.length / 2), sorted.length - 1] : [0];
  const h = hover !== null ? sorted[hover] : null;

  return (
    <div className="relative">
      <svg viewBox={`0 0 ${width} ${height}`} className="h-auto w-full" role="img"
        aria-label={`Blood pressure chart with ${sorted.length} readings`} onMouseLeave={() => setHover(null)}>
        <rect x={pad.left} y={y(130)} width={width - pad.left - pad.right} height={Math.max(0, y(80) - y(130))} fill="#FEF3C7" opacity={0.35} />
        {ticks.map((v) => (
          <g key={v}>
            <line x1={pad.left} x2={width - pad.right} y1={y(v)} y2={y(v)} stroke={v === 130 || v === 80 ? "#F59E0B" : "#E2E8F0"}
              strokeDasharray={v === 130 || v === 80 ? "4 4" : undefined} strokeWidth={1} />
            <text x={pad.left - 6} y={y(v) + 4} textAnchor="end" fontSize="11" fill="#64748B">{Math.round(v)}</text>
          </g>
        ))}
        {dayTicks.map((i) => (
          <text key={i} x={x(times[i])} y={height - 8} textAnchor="middle" fontSize="11" fill="#64748B">
            {new Date(sorted[i].measured_at).toLocaleDateString([], { month: "short", day: "numeric" })}
          </text>
        ))}
        <path d={line("systolic")} fill="none" stroke="#1D4ED8" strokeWidth={2} />
        <path d={line("diastolic")} fill="none" stroke="#38BDF8" strokeWidth={2} />
        {sorted.map((p, i) => (
          <g key={i} onMouseEnter={() => setHover(i)}>
            <circle cx={x(times[i])} cy={y(p.systolic)} r={hover === i ? 5 : 3} fill="#1D4ED8" />
            <circle cx={x(times[i])} cy={y(p.diastolic)} r={hover === i ? 5 : 3} fill="#38BDF8" />
            <rect x={x(times[i]) - 8} y={pad.top} width={16} height={height - pad.top - pad.bottom} fill="transparent" />
          </g>
        ))}
      </svg>
      <div className="mt-2 flex flex-wrap items-center gap-4 text-xs text-slate-600">
        <span className="flex items-center gap-1.5"><span className="h-0.5 w-4 bg-sapphire-700" />Systolic</span>
        <span className="flex items-center gap-1.5"><span className="h-0.5 w-4 bg-telemetry-cyan" />Diastolic</span>
        <span className="flex items-center gap-1.5"><span className="h-0 w-4 border-t border-dashed border-amber-500" />130/80 reference</span>
        {h && (
          <span className="ml-auto rounded-md bg-slate-900 px-2 py-1 font-medium text-white tabular-nums">
            {h.systolic}/{h.diastolic} mmHg · {new Date(h.measured_at).toLocaleString([], { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" })}
          </span>
        )}
      </div>
    </div>
  );
}
