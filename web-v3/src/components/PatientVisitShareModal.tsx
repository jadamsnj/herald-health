"use client";

import React from "react";
import { Printer, ShieldCheck, X } from "lucide-react";
import { PatientRecord } from "@/lib/types";
import { TelemetryPod } from "./TelemetryPod";

interface PatientVisitShareModalProps {
  patient: PatientRecord;
  reportDate: string;
  onClose: () => void;
}

export function PatientVisitShareModal({
  patient,
  reportDate,
  onClose,
}: PatientVisitShareModalProps) {
  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/70 p-4 backdrop-blur-sm">
      <div className="max-h-[92vh] w-full max-w-4xl overflow-y-auto rounded-2xl border border-silver-200 bg-surface p-6 shadow-2xl">
        {/* Privacy-Safe Header (Zero other patients, zero billing codes, zero raw triage labels) */}
        <div className="flex flex-wrap items-start justify-between gap-4 border-b border-silver-200 pb-4">
          <div>
            <div className="inline-flex items-center gap-1.5 rounded-full border border-sapphire-200 bg-sapphire-50 px-3 py-1 text-xs font-semibold text-sapphire-800">
              <ShieldCheck className="h-3.5 w-3.5" />
              Exam-Room Patient Visit Share · Privacy Mode Active
            </div>
            <h2 className="mt-2 font-serif text-3xl text-slate-900">
              {patient.fullName} — 21-Day Recovery &amp; Home Vitals
            </h2>
            <p className="text-xs text-slate-500">
              Reviewed with {patient.assignedClinicianName} · Visit Date {reportDate}
            </p>
          </div>

          <div className="flex items-center gap-2 print:hidden">
            <button
              type="button"
              onClick={() => window.print()}
              className="inline-flex items-center gap-1.5 rounded-lg border border-silver-200 bg-canvas px-3 py-2 text-xs font-semibold text-slate-700 hover:bg-silver-100"
            >
              <Printer className="h-4 w-4 text-sapphire-700" />
              Print Patient Summary
            </button>
            <button
              type="button"
              onClick={onClose}
              className="inline-flex items-center gap-1 rounded-lg bg-slate-900 px-3 py-2 text-xs font-semibold text-white hover:bg-slate-800"
            >
              <X className="h-4 w-4" />
              Return to Clinic View
            </button>
          </div>
        </div>

        {/* High-Contrast Dark Telemetry Strip */}
        <div className="mt-5">
          <TelemetryPod patient={patient} patientShareMode />
        </div>

        {/* Patient-Friendly Vitals & Check-In Reflection */}
        <div className="mt-5 grid gap-4 md:grid-cols-2">
          <div className="rounded-xl border border-silver-200 bg-canvas p-4">
            <h3 className="text-sm font-semibold text-slate-900">
              Recent Home Blood Pressure &amp; Weight
            </h3>
            {patient.spotMeasurements.length === 0 ? (
              <p className="mt-2 text-xs text-slate-500">
                No recent cuff or scale measurements recorded yet.
              </p>
            ) : (
              <ul className="mt-2.5 space-y-2 text-xs">
                {patient.spotMeasurements.map((s) => (
                  <li
                    key={s.id}
                    className="flex items-center justify-between rounded-lg bg-surface px-3 py-2 shadow-sm"
                  >
                    <span className="font-mono text-sm font-semibold tabular-nums text-slate-900">
                      {s.kind === "blood_pressure"
                        ? `${s.systolic}/${s.diastolic} mmHg`
                        : `${s.weight} ${s.unit}`}
                    </span>
                    <span className="font-mono text-[11px] text-slate-500">
                      {s.measuredAt.slice(0, 10)} · {s.deviceModel}
                    </span>
                  </li>
                ))}
              </ul>
            )}
          </div>

          <div className="rounded-xl border border-silver-200 bg-canvas p-4">
            <h3 className="text-sm font-semibold text-slate-900">
              Your Care Plan &amp; Shared Check-In
            </h3>
            <p className="mt-2 text-xs leading-relaxed text-slate-700">
              <span className="font-semibold">Monitoring Cadence:</span>{" "}
              {patient.monitoringPlan.cadence.replace("_", " ")} review of{" "}
              {patient.monitoringPlan.metrics.join(", ")}.
            </p>
            {patient.todayCheckIn.received && (
              <div className="mt-3 rounded-lg bg-surface p-3 text-xs text-slate-700 shadow-sm">
                <div className="font-semibold text-slate-900">Today&apos;s Check-In Note</div>
                <p className="mt-1 italic">
                  &ldquo;{patient.todayCheckIn.note || "Feeling steady."}&rdquo;
                </p>
              </div>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
