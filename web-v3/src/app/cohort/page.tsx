"use client";

import React, { useMemo, useState } from "react";
import { Download, Search, Sparkles } from "lucide-react";
import { TopCommandBar } from "@/components/TopCommandBar";
import { INITIAL_COHORT_PATIENTS } from "@/lib/mockCohortData";
import { PatientRecord } from "@/lib/types";

const PRESET_QUERIES = [
  { id: "all", label: "All Monitored Patients" },
  { id: "illness_no_alcohol", label: "Drift >= 2d Without Alcohol" },
  { id: "near_99457", label: "Near CPT 99457 (10–19 Call Mins)" },
  { id: "scheduled_today", label: "Scheduled for Clinic Visit Today" },
];

const EXPORTABLE_COLUMNS = [
  { key: "patientId", label: "Patient ID" },
  { key: "fullName", label: "Patient Name" },
  { key: "age", label: "Age" },
  { key: "tier", label: "Triage Tier" },
  { key: "priorityScore", label: "Priority Score" },
  { key: "streakDays", label: "Drift Streak (d)" },
  { key: "rhr", label: "RHR Today (bpm)" },
  { key: "hrv", label: "HRV Today (ms)" },
  { key: "spo2", label: "SpO2 (%)" },
  { key: "symptoms", label: "Symptoms" },
  { key: "rpmMins", label: "RPM Call Mins" },
  { key: "visit", label: "Today's Visit" },
] as const;

export default function CohortExplorerPage() {
  const [reportDate, setReportDate] = useState("2026-12-01");
  const [preset, setPreset] = useState("all");
  const [nlQuery, setNlQuery] = useState("");
  const [selectedCols, setSelectedCols] = useState<string[]>(
    EXPORTABLE_COLUMNS.map((c) => c.key)
  );

  const filtered = useMemo(() => {
    return INITIAL_COHORT_PATIENTS.filter((p) => {
      if (preset === "illness_no_alcohol") {
        const hasAlcohol = p.todayCheckIn.lifestyle.some((l) =>
          l.toLowerCase().includes("alcohol")
        );
        return p.streakDays >= 2 && !hasAlcohol;
      }
      if (preset === "near_99457") {
        return (
          p.rpmTracker.interactiveMinutesMonth >= 10 &&
          p.rpmTracker.interactiveMinutesMonth <= 19
        );
      }
      if (preset === "scheduled_today") {
        return Boolean(p.appointment);
      }
      if (nlQuery.trim()) {
        const q = nlQuery.toLowerCase();
        if (q.includes("over 40") && p.age <= 40) return false;
        if (q.includes("no alcohol") && p.todayCheckIn.lifestyle.some((l) => l.toLowerCase().includes("alcohol"))) {
          return false;
        }
        if (q.includes("action") && p.tier !== "ACTION_REQUIRED") return false;
        if (
          !q.includes("over 40") &&
          !q.includes("no alcohol") &&
          !q.includes("action") &&
          !p.fullName.toLowerCase().includes(q) &&
          !p.primaryDeviceLabel.toLowerCase().includes(q)
        ) {
          return false;
        }
      }
      return true;
    });
  }, [nlQuery, preset]);

  function getCell(p: PatientRecord, colKey: string): string {
    switch (colKey) {
      case "patientId":
        return p.patientId;
      case "fullName":
        return p.fullName;
      case "age":
        return String(p.age);
      case "tier":
        return p.tier;
      case "priorityScore":
        return String(p.priorityScore);
      case "streakDays":
        return String(p.streakDays);
      case "rhr":
        return p.todayMetrics.rhr !== null ? String(p.todayMetrics.rhr) : "";
      case "hrv":
        return p.todayMetrics.hrv !== null ? String(p.todayMetrics.hrv) : "";
      case "spo2":
        return p.todayMetrics.spo2 !== null ? String(p.todayMetrics.spo2) : "";
      case "symptoms":
        return p.todayCheckIn.symptoms.join("; ");
      case "rpmMins":
        return String(p.rpmTracker.interactiveMinutesMonth);
      case "visit":
        return p.appointment
          ? `${p.appointment.scheduledTimeLabel} (${p.appointment.fhirStatus})`
          : "";
      default:
        return "";
    }
  }

  function handleDownloadCsv() {
    const headers = EXPORTABLE_COLUMNS.filter((c) => selectedCols.includes(c.key));
    const lines = [
      headers.map((h) => `"${h.label}"`).join(","),
      ...filtered.map((p) =>
        headers
          .map((h) => `"${getCell(p, h.key).replace(/"/g, '""')}"`)
          .join(",")
      ),
    ];
    const blob = new Blob(["\ufeff" + lines.join("\n")], {
      type: "text/csv;charset=utf-8;",
    });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `herald_cohort_${reportDate}.csv`;
    a.click();
    URL.revokeObjectURL(url);
  }

  return (
    <div className="min-h-screen bg-canvas">
      <TopCommandBar reportDate={reportDate} onReportDateChange={setReportDate} />

      <main className="mx-auto max-w-[1600px] space-y-4 px-4 py-5">
        <section className="rounded-xl border border-silver-200 bg-surface p-4 shadow-clinical">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div>
              <h1 className="text-base font-bold text-slate-900">
                Natural-Language Cohort Explorer &amp; Custom Filter File Export
              </h1>
              <p className="text-xs text-slate-500">
                Deterministic SQL filtering paired with Amazon Bedrock Converse tool-calling.
              </p>
            </div>

            <button
              type="button"
              onClick={handleDownloadCsv}
              className="inline-flex items-center gap-1.5 rounded-lg bg-sapphire-700 px-3.5 py-2 text-xs font-semibold text-white shadow-sm hover:bg-sapphire-800"
            >
              <Download className="h-3.5 w-3.5" />
              Export Filtered CSV ({filtered.length} rows)
            </button>
          </div>

          {/* Search Input + Quick Clinical Presets */}
          <div className="mt-3 flex flex-wrap items-center gap-2">
            <div className="relative min-w-[280px] flex-1">
              <Sparkles className="pointer-events-none absolute left-3 top-2.5 h-4 w-4 text-sapphire-600" />
              <input
                type="text"
                value={nlQuery}
                onChange={(e) => {
                  setNlQuery(e.target.value);
                  setPreset("all");
                }}
                placeholder='Ask e.g. "Patients over 40 with action required and no alcohol"...'
                className="w-full rounded-lg border border-silver-300 bg-canvas py-2 pl-9 pr-3 text-xs text-slate-900 focus:border-sapphire-600 focus:bg-white focus:outline-none"
              />
            </div>

            {PRESET_QUERIES.map((q) => (
              <button
                key={q.id}
                type="button"
                onClick={() => {
                  setPreset(q.id);
                  setNlQuery("");
                }}
                className={`rounded-lg border px-3 py-2 text-xs font-medium transition ${
                  preset === q.id && !nlQuery
                    ? "border-sapphire-600 bg-sapphire-50 text-sapphire-800"
                    : "border-silver-200 bg-surface text-slate-700 hover:bg-silver-100"
                }`}
              >
                {q.label}
              </button>
            ))}
          </div>

          {/* Custom Export Column Selector */}
          <div className="mt-3 flex flex-wrap items-center gap-1.5 border-t border-silver-200 pt-3">
            <span className="mr-1 text-[11px] font-semibold text-slate-600">
              Included Columns:
            </span>
            {EXPORTABLE_COLUMNS.map((col) => {
              const active = selectedCols.includes(col.key);
              return (
                <button
                  key={col.key}
                  type="button"
                  onClick={() =>
                    setSelectedCols((prev) =>
                      prev.includes(col.key)
                        ? prev.length > 1
                          ? prev.filter((k) => k !== col.key)
                          : prev
                        : [...prev, col.key]
                    )
                  }
                  className={`rounded border px-2 py-0.5 text-[11px] font-medium ${
                    active
                      ? "border-sapphire-200 bg-sapphire-50 text-sapphire-800"
                      : "border-silver-200 bg-canvas text-slate-500"
                  }`}
                >
                  {col.label}
                </button>
              );
            })}
          </div>
        </section>

        {/* Results Table */}
        <section className="overflow-x-auto rounded-xl border border-silver-200 bg-surface shadow-clinical">
          <table className="w-full border-collapse text-left text-xs">
            <thead>
              <tr className="border-b border-silver-200 bg-canvas text-[11px] font-semibold uppercase tracking-wider text-slate-600">
                {EXPORTABLE_COLUMNS.filter((c) => selectedCols.includes(c.key)).map(
                  (col) => (
                    <th key={col.key} className="px-3.5 py-2.5">
                      {col.label}
                    </th>
                  )
                )}
              </tr>
            </thead>
            <tbody className="divide-y divide-silver-200 tabular-nums">
              {filtered.map((p) => (
                <tr key={p.patientId} className="hover:bg-sapphire-50/40">
                  {EXPORTABLE_COLUMNS.filter((c) => selectedCols.includes(c.key)).map(
                    (col) => (
                      <td key={col.key} className="px-3.5 py-2.5 font-mono text-slate-800">
                        {getCell(p, col.key) || "—"}
                      </td>
                    )
                  )}
                </tr>
              ))}
            </tbody>
          </table>
        </section>
      </main>
    </div>
  );
}
