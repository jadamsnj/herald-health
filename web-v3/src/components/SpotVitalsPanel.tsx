"use client";

import React, { useState } from "react";
import { HeartPulse, Plus, Scale } from "lucide-react";
import { PatientRecord, SpotMeasurement } from "@/lib/types";
import { postSpotMeasurement } from "@/lib/api";

interface SpotVitalsPanelProps {
  patient: PatientRecord;
  onAddSpotVital: (patientId: string, created: SpotMeasurement) => void;
}

export function SpotVitalsPanel({ patient, onAddSpotVital }: SpotVitalsPanelProps) {
  const [showForm, setShowForm] = useState(false);
  const [kind, setKind] = useState<"blood_pressure" | "weight">("blood_pressure");
  const [systolic, setSystolic] = useState("120");
  const [diastolic, setDiastolic] = useState("78");
  const [weight, setWeight] = useState("160.0");
  const [weightUnit, setWeightUnit] = useState<"lb" | "kg">("lb");
  const [quality, setQuality] = useState("ok");
  const [error, setError] = useState<string | null>(null);

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    setError(null);
    const nowIso = new Date().toISOString();

    if (kind === "blood_pressure") {
      const sys = Number(systolic);
      const dia = Number(diastolic);
      if (!sys || !dia || sys <= dia) {
        setError("Systolic pressure must exceed diastolic pressure in one paired cuff event.");
        return;
      }
      const item: SpotMeasurement = {
        id: `spot_local_${Date.now()}`,
        kind: "blood_pressure",
        measuredAt: nowIso,
        receivedAt: nowIso,
        systolic: sys,
        diastolic: dia,
        unit: "mmHg",
        quality: quality || null,
        provider: "clinic_manual_cuff",
        deviceModel: "In-Clinic Validated Cuff",
        deviceKey: "clinic_direct_01",
        origin: "direct",
      };
      await postSpotMeasurement(patient.patientId, {
        ...item,
        eventId: item.id,
      });
      onAddSpotVital(patient.patientId, item);
      setShowForm(false);
      return;
    }

    const wt = Number(weight);
    if (!wt || wt <= 0) {
      setError("Enter a positive weight measurement.");
      return;
    }
    const item: SpotMeasurement = {
      id: `spot_local_${Date.now()}`,
      kind: "weight",
      measuredAt: nowIso,
      receivedAt: nowIso,
      weight: wt,
      unit: weightUnit,
      quality: null,
      provider: "clinic_scale",
      deviceModel: "In-Clinic Scale",
      deviceKey: "clinic_scale_01",
      origin: "direct",
    };
    await postSpotMeasurement(patient.patientId, {
      ...item,
      eventId: item.id,
    });
    onAddSpotVital(patient.patientId, item);
    setShowForm(false);
  }

  return (
    <section className="rounded-xl border border-silver-200 bg-surface p-4 shadow-clinical">
      <div className="flex items-center justify-between gap-2 border-b border-silver-200 pb-2.5">
        <div>
          <h3 className="text-sm font-semibold text-slate-900">
            Spot Measurements (Blood Pressure &amp; Weight)
          </h3>
          <p className="text-[11px] text-slate-500">
            Preserves original unit, measured instant, receipt time, source key, and cuff quality.
          </p>
        </div>

        <button
          type="button"
          onClick={() => setShowForm((v) => !v)}
          className="inline-flex items-center gap-1 rounded-lg border border-silver-200 bg-canvas px-2.5 py-1 text-xs font-medium text-slate-700 hover:bg-silver-100"
        >
          <Plus className="h-3.5 w-3.5 text-sapphire-700" />
          Record Spot Vital
        </button>
      </div>

      {showForm && (
        <form
          onSubmit={handleSubmit}
          className="mt-3 rounded-lg border border-sapphire-200 bg-sapphire-50/50 p-3 text-xs"
        >
          <div className="flex flex-wrap items-center gap-2">
            <select
              value={kind}
              onChange={(e) => setKind(e.target.value as "blood_pressure" | "weight")}
              className="rounded-md border border-silver-300 bg-white px-2.5 py-1.5 font-medium text-slate-800"
            >
              <option value="blood_pressure">Paired Blood Pressure (mmHg)</option>
              <option value="weight">Body Weight (lb / kg)</option>
            </select>

            {kind === "blood_pressure" ? (
              <>
                <input
                  type="number"
                  value={systolic}
                  onChange={(e) => setSystolic(e.target.value)}
                  placeholder="Systolic"
                  className="w-24 rounded-md border border-silver-300 bg-white px-2.5 py-1.5 font-mono"
                />
                <span className="font-mono text-slate-500">/</span>
                <input
                  type="number"
                  value={diastolic}
                  onChange={(e) => setDiastolic(e.target.value)}
                  placeholder="Diastolic"
                  className="w-24 rounded-md border border-silver-300 bg-white px-2.5 py-1.5 font-mono"
                />
                <select
                  value={quality}
                  onChange={(e) => setQuality(e.target.value)}
                  className="rounded-md border border-silver-300 bg-white px-2.5 py-1.5 text-slate-700"
                >
                  <option value="ok">Quality: ok</option>
                  <option value="position: sitting">Position: sitting</option>
                  <option value="motion flagged">Motion flagged</option>
                  <option value="cuff fit loose">Cuff fit loose</option>
                </select>
              </>
            ) : (
              <>
                <input
                  type="number"
                  step="0.1"
                  value={weight}
                  onChange={(e) => setWeight(e.target.value)}
                  className="w-28 rounded-md border border-silver-300 bg-white px-2.5 py-1.5 font-mono"
                />
                <select
                  value={weightUnit}
                  onChange={(e) => setWeightUnit(e.target.value as "lb" | "kg")}
                  className="rounded-md border border-silver-300 bg-white px-2 py-1.5 font-mono"
                >
                  <option value="lb">lb</option>
                  <option value="kg">kg</option>
                </select>
              </>
            )}

            <button
              type="submit"
              className="rounded-md bg-sapphire-700 px-3 py-1.5 font-semibold text-white hover:bg-sapphire-800"
            >
              Save Immutable Event
            </button>
          </div>
          {error && <p className="mt-2 font-medium text-rose-700">{error}</p>}
        </form>
      )}

      {patient.spotMeasurements.length === 0 ? (
        <p className="mt-3 text-xs text-slate-500">
          No spot blood pressure or weight observations recorded on or before this report date.
        </p>
      ) : (
        <div className="mt-3 divide-y divide-silver-200">
          {patient.spotMeasurements.map((obs) => (
            <div
              key={obs.id}
              className="flex flex-wrap items-center justify-between gap-2 py-2.5 text-xs"
            >
              <div className="flex items-center gap-2.5">
                <div className="flex h-7 w-7 items-center justify-center rounded-md border border-silver-200 bg-canvas text-sapphire-700">
                  {obs.kind === "blood_pressure" ? (
                    <HeartPulse className="h-3.5 w-3.5" />
                  ) : (
                    <Scale className="h-3.5 w-3.5" />
                  )}
                </div>
                <div>
                  <div className="flex items-center gap-2">
                    <span className="font-mono text-sm font-semibold tabular-nums text-slate-900">
                      {obs.kind === "blood_pressure"
                        ? `${obs.systolic}/${obs.diastolic} mmHg`
                        : `${obs.weight} ${obs.unit}`}
                    </span>
                    <span
                      className={`rounded px-1.5 py-0.5 text-[10px] font-medium ${
                        obs.quality && obs.quality.includes("motion")
                          ? "border border-amber-200 bg-amber-50 text-amber-800"
                          : "border border-silver-200 bg-canvas text-slate-600"
                      }`}
                    >
                      {obs.quality ?? "quality: unknown"}
                    </span>
                  </div>
                  <div className="text-[11px] text-slate-500">
                    {obs.deviceModel} ({obs.provider} · {obs.origin}) · key{" "}
                    <span className="font-mono">{obs.deviceKey.slice(0, 8)}</span>
                  </div>
                </div>
              </div>

              <div className="text-right font-mono text-[11px] tabular-nums text-slate-500">
                <div>Measured: {obs.measuredAt.slice(0, 16).replace("T", " ")}</div>
                <div>Received: {obs.receivedAt.slice(11, 19)} UTC</div>
              </div>
            </div>
          ))}
        </div>
      )}
    </section>
  );
}
