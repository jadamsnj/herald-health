"use client";

import React from "react";

/** Small trend line for a metric card. Missing days are simply not drawn. */
export function Sparkline({ points, height = 36, stroke = "#1D4ED8" }: { points: { date: string; value: number }[]; height?: number; stroke?: string }) {
  if (points.length < 2) return <div style={{ height }} className="text-[11px] text-slate-400">Not enough data for a trend</div>;
  const width = 160;
  const values = points.map((p) => p.value);
  const lo = Math.min(...values), hi = Math.max(...values);
  const x = (i: number) => 2 + (i / (points.length - 1)) * (width - 4);
  const y = (v: number) => 2 + (1 - (hi === lo ? 0.5 : (v - lo) / (hi - lo))) * (height - 4);
  const d = points.map((p, i) => `${i ? "L" : "M"}${x(i).toFixed(1)},${y(p.value).toFixed(1)}`).join(" ");
  return (
    <svg viewBox={`0 0 ${width} ${height}`} className="w-full" style={{ height }} role="img"
      aria-label={`Trend from ${values[0]} to ${values[values.length - 1]}`}>
      <path d={d} fill="none" stroke={stroke} strokeWidth={2} strokeLinejoin="round" strokeLinecap="round" />
      <circle cx={x(points.length - 1)} cy={y(values[values.length - 1])} r={3} fill={stroke} />
    </svg>
  );
}
