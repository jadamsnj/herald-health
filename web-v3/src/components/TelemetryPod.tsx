"use client";

import React, { useMemo, useState } from "react";
import { Activity, HeartPulse, ShieldCheck, Watch } from "lucide-react";
import { DailyPoint, PatientRecord } from "@/lib/types";

type SignalKey = "rhr" | "hrv" | "spo2";

interface TelemetryPodProps {
  patient: PatientRecord;
  patientShareMode?: boolean;
}

export function TelemetryPod({ patient, patientShareMode = false }: TelemetryPodProps) {
  const [activeSignal, setActiveSignal] = useState<SignalKey>(
    patient.todayMetrics.spo2 !== null && patient.todayMetrics.spo2 < 90 ? "spo2" : "hrv"
  );
  const [hoverIdx, setHoverIdx] = useState<number | null>(null);

  const series = patient.series21d;
  const inspectedIndex = hoverIdx !== null ? hoverIdx : series.length - 1;
  const inspectedPoint: DailyPoint | undefined = series[inspectedIndex];

  const signalMeta = useMemo(() => {
    if (activeSignal === "rhr") {
      return {
        label: "Resting Heart Rate",
        unit: "bpm",
        baseMean: patient.baselines.rhrMean,
        baseStd: patient.baselines.rhrStd,
        getValue: (d: DailyPoint) => d.rhr,
      };
    }
    if (activeSignal === "spo2") {
      return {
        label: "Overnight Blood Oxygen (SpO2)",
        unit: "%",
        baseMean: patient.baselines.spo2Mean,
        baseStd: 1.0,
        getValue: (d: DailyPoint) => d.spo2,
      };
    }
    return {
      label: "Overnight HRV (rMSSD)",
      unit: "ms",
      baseMean: patient.baselines.hrvMean,
      baseStd: patient.baselines.hrvStd,
      getValue: (d: DailyPoint) => d.hrv,
    };
  }, [activeSignal, patient.baselines]);

  const chartGeometry = useMemo(() => {
    const width = 760;
    const height = 195;
    const padX = 28;
    const padY = 22;

    const validVals = series
      .map((pt) => signalMeta.getValue(pt))
      .filter((v): v is number => v !== null);

    const bandLow = signalMeta.baseMean - signalMeta.baseStd;
    const bandHigh = signalMeta.baseMean + signalMeta.baseStd;

    const minVal = Math.min(...(validVals.length ? validVals : [bandLow]), bandLow) - 2;
    const maxVal = Math.max(...(validVals.length ? validVals : [bandHigh]), bandHigh) + 2;
    const span = Math.max(1, maxVal - minVal);

    const toX = (idx: number) =>
      padX + (idx / Math.max(1, series.length - 1)) * (width - padX * 2);
    const toY = (val: number) =>
      height - padY - ((val - minVal) / span) * (height - padY * 2);

    // Build SVG path breaking cleanly across missing sync gaps
    let pathD = "";
    let penDown = false;
    const plottedNodes: Array<{
      idx: number;
      x: number;
      y: number;
      val: number;
      point: DailyPoint;
      outOfBand: boolean;
    }> = [];

    series.forEach((pt, idx) => {
      const val = signalMeta.getValue(pt);
      if (val === null) {
        penDown = false;
        return;
      }
      const x = toX(idx);
      const y = toY(val);
      pathD += `${penDown ? "L" : "M"} ${x.toFixed(1)} ${y.toFixed(1)} `;
      penDown = true;

      const outOfBand =
        (activeSignal === "rhr" && val > signalMeta.baseMean + 2 * signalMeta.baseStd) ||
        (activeSignal === "hrv" && val < signalMeta.baseMean - 2 * signalMeta.baseStd) ||
        (activeSignal === "spo2" && val < 92);

      plottedNodes.push({ idx, x, y, val, point: pt, outOfBand });
    });

    return {
      width,
      height,
      bandTopY: toY(bandHigh),
      bandBottomY: toY(bandLow),
      meanY: toY(signalMeta.baseMean),
      pathD,
      plottedNodes,
      toX,
    };
  }, [activeSignal, series, signalMeta]);

  const primarySource = patient.deviceSources[0];

  return (
    <section
      aria-label="21-Day Physiological Telemetry"
      className="rounded-xl border border-telemetry-700 bg-gradient-to-b from-telemetry-900 to-telemetry-950 p-4 text-slate-100 shadow-telemetry"
    >
      {/* Pod Header */}
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-telemetry-800 pb-3">
        <div>
          <div className="flex items-center gap-2">
            <span className="inline-flex items-center gap-1 rounded-md border border-sky-400/30 bg-sky-400/10 px-2 py-0.5 text-[11px] font-medium text-sky-300">
              <Watch className="h-3 w-3" />
              {patient.primaryDeviceLabel}
            </span>
            {primarySource && (
              <span className="font-mono text-[11px] text-slate-400">
                {primarySource.wearTimeVerified
                  ? `Verified wear: ${patient.todayMetrics.wearHours ?? "—"}h`
                  : patient.todayMetrics.sleepMins
                  ? `Sleep proxy: ${(patient.todayMetrics.sleepMins / 60).toFixed(1)}h non-nap`
                  : "Wear time unverified"}
              </span>
            )}
          </div>
          <h3 className="mt-1 text-sm font-semibold tracking-tight text-white">
            21-Day Personal Recovery Trajectory &amp; Baseline Band
          </h3>
        </div>

        {/* Signal Switcher Tabs */}
        <div className="flex items-center gap-1 rounded-lg border border-telemetry-700 bg-telemetry-950/80 p-1">
          {(
            [
              { id: "hrv", label: "HRV (rMSSD)", value: patient.todayMetrics.hrv, unit: "ms" },
              { id: "rhr", label: "Resting HR", value: patient.todayMetrics.rhr, unit: "bpm" },
              { id: "spo2", label: "SpO2", value: patient.todayMetrics.spo2, unit: "%" },
            ] as const
          ).map((tab) => {
            const selected = activeSignal === tab.id;
            return (
              <button
                key={tab.id}
                type="button"
                onClick={() => setActiveSignal(tab.id)}
                className={`rounded-md px-2.5 py-1 text-left transition ${
                  selected
                    ? "bg-sapphire-600 text-white shadow"
                    : "text-slate-300 hover:bg-telemetry-800 hover:text-white"
                }`}
              >
                <div className="text-[10px] uppercase tracking-wider opacity-80">{tab.label}</div>
                <div className="font-mono text-xs font-semibold tabular-nums">
                  {tab.value !== null ? `${tab.value} ${tab.unit}` : "—"}
                </div>
              </button>
            );
          })}
        </div>
      </div>

      {/* KPI Strip vs Personal 21d Baseline */}
      <div className="mt-3 grid grid-cols-2 gap-2.5 sm:grid-cols-4">
        <div className="rounded-lg border border-telemetry-800 bg-telemetry-800/40 px-3 py-2">
          <div className="text-[11px] text-slate-400">Overnight HRV</div>
          <div className="mt-0.5 flex items-baseline justify-between gap-2">
            <span className="font-mono text-base font-semibold tabular-nums text-white">
              {patient.todayMetrics.hrv !== null ? `${patient.todayMetrics.hrv} ms` : "No sync"}
            </span>
            <span className="font-mono text-[11px] tabular-nums text-sky-300">
              21d: {patient.baselines.hrvMean}±{patient.baselines.hrvStd}
            </span>
          </div>
        </div>

        <div className="rounded-lg border border-telemetry-800 bg-telemetry-800/40 px-3 py-2">
          <div className="text-[11px] text-slate-400">Resting HR</div>
          <div className="mt-0.5 flex items-baseline justify-between gap-2">
            <span className="font-mono text-base font-semibold tabular-nums text-white">
              {patient.todayMetrics.rhr !== null ? `${patient.todayMetrics.rhr} bpm` : "No sync"}
            </span>
            <span className="font-mono text-[11px] tabular-nums text-sky-300">
              21d: {patient.baselines.rhrMean}±{patient.baselines.rhrStd}
            </span>
          </div>
        </div>

        <div className="rounded-lg border border-telemetry-800 bg-telemetry-800/40 px-3 py-2">
          <div className="text-[11px] text-slate-400">Resp Rate / Temp</div>
          <div className="mt-0.5 flex items-baseline justify-between gap-2">
            <span className="font-mono text-base font-semibold tabular-nums text-white">
              {patient.todayMetrics.resp !== null ? `${patient.todayMetrics.resp} brpm` : "—"}
            </span>
            <span className="font-mono text-[11px] tabular-nums text-slate-300">
              {patient.todayMetrics.tempDelta !== null
                ? `${patient.todayMetrics.tempDelta >= 0 ? "+" : ""}${patient.todayMetrics.tempDelta}°C`
                : "21d: " + patient.baselines.respMean}
            </span>
          </div>
        </div>

        <div className="rounded-lg border border-telemetry-800 bg-telemetry-800/40 px-3 py-2">
          <div className="text-[11px] text-slate-400">Mean SpO2</div>
          <div className="mt-0.5 flex items-baseline justify-between gap-2">
            <span
              className={`font-mono text-base font-semibold tabular-nums ${
                patient.todayMetrics.spo2 !== null && patient.todayMetrics.spo2 < 90
                  ? "text-rose-400"
                  : "text-white"
              }`}
            >
              {patient.todayMetrics.spo2 !== null ? `${patient.todayMetrics.spo2}%` : "—"}
            </span>
            <span className="font-mono text-[11px] tabular-nums text-sky-300">
              21d: {patient.baselines.spo2Mean}%
            </span>
          </div>
        </div>
      </div>

      {/* Synchronized SVG Curve + 21d Baseline Band */}
      <div className="mt-3 rounded-lg border border-telemetry-800 bg-telemetry-950/70 p-2.5">
        <div className="mb-1.5 flex flex-wrap items-center justify-between gap-2 text-xs">
          <div className="flex items-center gap-3">
            <span className="font-medium text-sky-300">{signalMeta.label}</span>
            <span className="inline-flex items-center gap-1 text-[11px] text-slate-400">
              <span className="inline-block h-2 w-4 rounded-sm bg-slate-400/25 ring-1 ring-slate-400/40" />
              21d Personal Band ({signalMeta.baseMean} ± {signalMeta.baseStd} {signalMeta.unit})
            </span>
          </div>

          {inspectedPoint && (
            <div className="flex flex-wrap items-center gap-2 font-mono text-[11px] tabular-nums text-slate-200">
              <span className="rounded bg-telemetry-800 px-1.5 py-0.5 text-sky-300">
                {inspectedPoint.date}
              </span>
              <span>RHR {inspectedPoint.rhr ?? "—"}</span>
              <span>HRV {inspectedPoint.hrv ?? "—"}</span>
              <span>SpO2 {inspectedPoint.spo2 !== null ? `${inspectedPoint.spo2}%` : "—"}</span>
              {inspectedPoint.spotBpSys && (
                <span className="rounded bg-sapphire-700/60 px-1.5 py-0.5 text-white">
                  BP {inspectedPoint.spotBpSys}/{inspectedPoint.spotBpDia} mmHg
                </span>
              )}
              {inspectedPoint.symptoms.length > 0 && (
                <span className="rounded bg-amber-500/20 px-1.5 py-0.5 text-amber-300">
                  {inspectedPoint.symptoms.join(", ")}
                </span>
              )}
            </div>
          )}
        </div>

        <svg
          viewBox={`0 0 ${chartGeometry.width} ${chartGeometry.height}`}
          className="h-44 w-full select-none overflow-visible"
          onMouseLeave={() => setHoverIdx(null)}
        >
          {/* Shaded 21-day personal baseline band */}
          <rect
            x={28}
            y={Math.min(chartGeometry.bandTopY, chartGeometry.bandBottomY)}
            width={chartGeometry.width - 56}
            height={Math.max(4, Math.abs(chartGeometry.bandBottomY - chartGeometry.bandTopY))}
            fill="rgba(148, 163, 184, 0.16)"
          />
          {/* Dashed baseline mean */}
          <line
            x1={28}
            x2={chartGeometry.width - 28}
            y1={chartGeometry.meanY}
            y2={chartGeometry.meanY}
            stroke="rgba(148, 163, 184, 0.55)"
            strokeDasharray="4 4"
            strokeWidth={1.2}
          />

          {/* Hover vertical guide */}
          {inspectedPoint && (
            <line
              x1={chartGeometry.toX(inspectedIndex)}
              x2={chartGeometry.toX(inspectedIndex)}
              y1={12}
              y2={chartGeometry.height - 16}
              stroke="rgba(56, 189, 248, 0.35)"
              strokeWidth={1}
            />
          )}

          {/* Signal trajectory path */}
          <path
            d={chartGeometry.pathD}
            fill="none"
            stroke="#38BDF8"
            strokeWidth={2.5}
            strokeLinecap="round"
            strokeLinejoin="round"
          />

          {/* Plotted points + BP/Symptom markers */}
          {chartGeometry.plottedNodes.map((node) => (
            <g key={node.point.date}>
              {node.point.spotBpSys && (
                <rect
                  x={node.x - 4}
                  y={chartGeometry.height - 14}
                  width={8}
                  height={8}
                  rx={2}
                  fill="#60A5FA"
                />
              )}
              <circle
                cx={node.x}
                cy={node.y}
                r={inspectedIndex === node.idx ? 5.5 : node.outOfBand ? 4.5 : 3}
                fill={node.outOfBand ? "#F87171" : "#38BDF8"}
                stroke="#0B132B"
                strokeWidth={1.5}
              />
            </g>
          ))}

          {/* Invisible hover columns for smooth scrubbing across all 21 days */}
          {series.map((pt, idx) => {
            const colWidth = (chartGeometry.width - 56) / series.length;
            return (
              <rect
                key={`hit_${pt.date}`}
                x={chartGeometry.toX(idx) - colWidth / 2}
                y={0}
                width={colWidth}
                height={chartGeometry.height}
                fill="transparent"
                className="cursor-crosshair"
                onMouseEnter={() => setHoverIdx(idx)}
              />
            );
          })}
        </svg>

        {/* Provenance footer */}
        {!patientShareMode && primarySource && (
          <div className="mt-1 flex flex-wrap items-center justify-between gap-2 border-t border-telemetry-800/80 pt-2 text-[11px] text-slate-400">
            <div className="flex flex-wrap items-center gap-3 font-mono">
              <span>Latest day: {primarySource.latestDay ?? "—"}</span>
              <span>
                Received:{" "}
                {primarySource.receivedAtUtc
                  ? primarySource.receivedAtUtc.slice(11, 16) + " UTC"
                  : "—"}
              </span>
              <span>
                Provider sync:{" "}
                {primarySource.providerSyncedAtUtc
                  ? primarySource.providerSyncedAtUtc.slice(11, 16) + " UTC"
                  : "—"}
              </span>
            </div>
            <span className="inline-flex items-center gap-1 text-sky-300">
              <ShieldCheck className="h-3.5 w-3.5" />
              Source-isolated 21d baseline
            </span>
          </div>
        )}
      </div>
    </section>
  );
}
