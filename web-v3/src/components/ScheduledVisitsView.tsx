"use client";

import React, { useState } from "react";
import { Calendar, Check, Copy, Eye, Upload, UserCheck } from "lucide-react";
import { FhirAppointmentStatus, PatientRecord } from "@/lib/types";

interface ScheduledVisitsViewProps {
  patients: PatientRecord[];
  selectedPatientId: string;
  onSelectPatient: (patientId: string) => void;
  onOpenVisitShare: (patientId: string) => void;
  onUpdateAppointmentStatus: (patientId: string, status: FhirAppointmentStatus) => void;
  onAttachCsvSchedule: (rows: Array<{ patientId: string; timeLabel: string; visitType: string; room: string }>) => void;
}

const STATUS_STYLES: Record<FhirAppointmentStatus, string> = {
  arrived: "border-emerald-200 bg-emerald-50 text-emerald-800",
  "checked-in": "border-sapphire-200 bg-sapphire-50 text-sapphire-800",
  booked: "border-silver-200 bg-canvas text-slate-700",
  fulfilled: "border-slate-200 bg-slate-100 text-slate-500",
  cancelled: "border-rose-200 bg-rose-50 text-rose-700",
};

export function ScheduledVisitsView({
  patients,
  selectedPatientId,
  onSelectPatient,
  onOpenVisitShare,
  onUpdateAppointmentStatus,
  onAttachCsvSchedule,
}: ScheduledVisitsViewProps) {
  const [copiedId, setCopiedId] = useState<string | null>(null);

  const scheduledPatients = patients
    .filter((p) => p.appointment && p.appointment.fhirStatus !== "cancelled")
    .sort((a, b) =>
      (a.appointment?.scheduledStartIso || "").localeCompare(
        b.appointment?.scheduledStartIso || ""
      )
    );

  async function handleCopyPreVisitBrief(p: PatientRecord) {
    const bp = p.spotMeasurements.find((s) => s.kind === "blood_pressure");
    const snippet = [
      `PRE-VISIT WEARABLE & HOME VITALS SUMMARY — ${p.fullName} (${p.age}y)`,
      `Scheduled Visit: ${p.appointment?.scheduledTimeLabel} · ${p.appointment?.visitType}`,
      `21-Day Baseline Status: ${p.tier} (Priority ${p.priorityScore}/100) — ${p.headlineSummary}`,
      `Today vs 21d Mean: RHR ${p.todayMetrics.rhr ?? "—"} bpm (21d ${p.baselines.rhrMean}), HRV ${p.todayMetrics.hrv ?? "—"} ms (21d ${p.baselines.hrvMean}), SpO2 ${p.todayMetrics.spo2 ?? "—"}%`,
      bp
        ? `Latest Spot BP: ${bp.systolic}/${bp.diastolic} mmHg (${bp.quality ?? "ok"})`
        : "Latest Spot BP: None recorded",
      `Morning Check-In: ${
        p.todayCheckIn.received
          ? `Energy ${p.todayCheckIn.energy}/5, Symptoms [${
              p.todayCheckIn.symptoms.join(", ") || "None"
            }] — "${p.todayCheckIn.note ?? ""}"`
          : "Not submitted today"
      }`,
    ].join("\n");

    await navigator.clipboard.writeText(snippet);
    setCopiedId(p.patientId);
    setTimeout(() => setCopiedId(null), 1800);
  }

  function handleCsvFileUpload(e: React.ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0];
    if (!file) return;
    const reader = new FileReader();
    reader.onload = () => {
      const text = String(reader.result || "");
      const lines = text.split(/\r?\n/).filter((l) => l.trim().length > 0);
      const imported: Array<{ patientId: string; timeLabel: string; visitType: string; room: string }> = [];
      for (let i = 1; i < lines.length; i++) {
        const cols = lines[i].split(",").map((c) => c.trim());
        if (cols.length >= 2 && cols[0]) {
          imported.push({
            patientId: cols[0],
            timeLabel: cols[1] || "02:30 PM",
            visitType: cols[2] || "Scheduled Clinic Visit",
            room: cols[3] || "Exam Room 2",
          });
        }
      }
      if (imported.length > 0) {
        onAttachCsvSchedule(imported);
      }
    };
    reader.readAsText(file);
  }

  return (
    <div className="space-y-2.5">
      <div className="flex items-center justify-between rounded-lg border border-silver-200 bg-canvas px-3 py-2">
        <div className="flex items-center gap-1.5 text-xs font-medium text-slate-700">
          <Calendar className="h-3.5 w-3.5 text-sapphire-700" />
          <span>{scheduledPatients.length} Patients on Today&apos;s Schedule</span>
        </div>

        <label className="inline-flex cursor-pointer items-center gap-1 rounded-md border border-silver-200 bg-surface px-2 py-1 text-[11px] font-medium text-slate-700 hover:bg-silver-100">
          <Upload className="h-3 w-3 text-sapphire-700" />
          <span>Sync Schedule CSV</span>
          <input
            type="file"
            accept=".csv"
            onChange={handleCsvFileUpload}
            className="hidden"
          />
        </label>
      </div>

      {scheduledPatients.map((p) => {
        const appt = p.appointment!;
        const active = p.patientId === selectedPatientId;
        const latestBp = p.spotMeasurements.find((s) => s.kind === "blood_pressure");

        return (
          <div
            key={appt.appointmentId}
            onClick={() => onSelectPatient(p.patientId)}
            className={`cursor-pointer rounded-xl border p-3 transition ${
              active
                ? "border-sapphire-600 bg-sapphire-50/70 shadow-sm"
                : "border-silver-200 bg-surface hover:border-silver-300"
            }`}
          >
            <div className="flex items-center justify-between gap-2">
              <span className="font-mono text-xs font-bold tabular-nums text-sapphire-700">
                {appt.scheduledTimeLabel} · {appt.room}
              </span>
              <select
                value={appt.fhirStatus}
                onClick={(e) => e.stopPropagation()}
                onChange={(e) =>
                  onUpdateAppointmentStatus(
                    p.patientId,
                    e.target.value as FhirAppointmentStatus
                  )
                }
                className={`rounded-full border px-2 py-0.5 text-[10px] font-semibold uppercase ${
                  STATUS_STYLES[appt.fhirStatus]
                }`}
              >
                <option value="arrived">arrived</option>
                <option value="checked-in">checked-in</option>
                <option value="booked">booked</option>
                <option value="fulfilled">fulfilled</option>
              </select>
            </div>

            <div className="mt-1 flex items-baseline justify-between gap-2">
              <div className="text-sm font-semibold text-slate-900">
                {p.fullName}{" "}
                <span className="text-xs font-normal text-slate-500">{p.age}y</span>
              </div>
              <span
                className={`rounded px-1.5 py-0.5 font-mono text-[10px] font-semibold ${
                  p.tier === "ACTION_REQUIRED"
                    ? "bg-rose-100 text-rose-800"
                    : p.tier === "WATCH_LIST"
                    ? "bg-amber-100 text-amber-800"
                    : "bg-emerald-100 text-emerald-800"
                }`}
              >
                {p.tier === "STABLE" ? "STABLE 21d" : `${p.tier} (${p.priorityScore})`}
              </span>
            </div>

            <p className="mt-0.5 text-[11px] font-medium text-slate-600">{appt.visitType}</p>

            {/* 2-Second Pre-Visit Vitals Glance */}
            <div className="mt-2 flex flex-wrap items-center gap-2 border-t border-silver-200/80 pt-2 font-mono text-[11px] tabular-nums text-slate-700">
              <span>RHR {p.todayMetrics.rhr ?? "—"}</span>
              <span>HRV {p.todayMetrics.hrv ?? "—"}</span>
              {latestBp && (
                <span className="rounded bg-silver-100 px-1.5 py-0.5 text-slate-800">
                  BP {latestBp.systolic}/{latestBp.diastolic}
                </span>
              )}
            </div>

            {/* Fast Pre-Visit Actions */}
            <div className="mt-2.5 flex items-center gap-1.5" onClick={(e) => e.stopPropagation()}>
              <button
                type="button"
                onClick={() => handleCopyPreVisitBrief(p)}
                className="inline-flex flex-1 items-center justify-center gap-1 rounded-md border border-silver-200 bg-white px-2 py-1 text-[11px] font-medium text-slate-700 hover:bg-silver-100"
              >
                {copiedId === p.patientId ? (
                  <>
                    <Check className="h-3 w-3 text-emerald-600" /> Copied Note
                  </>
                ) : (
                  <>
                    <Copy className="h-3 w-3 text-sapphire-700" /> Pre-Visit Note
                  </>
                )}
              </button>
              <button
                type="button"
                onClick={() => onOpenVisitShare(p.patientId)}
                className="inline-flex flex-1 items-center justify-center gap-1 rounded-md bg-sapphire-700 px-2 py-1 text-[11px] font-semibold text-white hover:bg-sapphire-800"
              >
                <Eye className="h-3 w-3" /> Patient Share
              </button>
            </div>
          </div>
        );
      })}
    </div>
  );
}
