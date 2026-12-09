"use client";

import React, { useEffect, useState } from "react";
import {
  CheckCircle2,
  Clock,
  PhoneCall,
  PhoneMissed,
  Play,
  ShieldCheck,
  Square,
} from "lucide-react";
import { MonitoringPlan, OutreachAttemptItem, PatientRecord, PlanMetricKey } from "@/lib/types";
import { postCallLog, postOutreachAttempt, saveBackendMonitoringPlan } from "@/lib/api";

interface OutreachAndPlanDrawerProps {
  patient: PatientRecord;
  reportDate: string;
  clinicId: string;
  activeClinicianId: string;
  activeClinicianName: string;
  onRecordOutreach: (patientId: string, item: OutreachAttemptItem) => void;
  onSaveMonitoringPlan: (patientId: string, nextPlan: MonitoringPlan) => void;
}

const ALL_PLAN_METRICS: Array<{ key: PlanMetricKey; label: string }> = [
  { key: "resting_hr", label: "Resting HR" },
  { key: "hrv", label: "HRV" },
  { key: "respiratory_rate", label: "Resp Rate" },
  { key: "oxygen_saturation", label: "SpO2" },
  { key: "sleep", label: "Sleep" },
  { key: "steps", label: "Steps" },
];

export function OutreachAndPlanDrawer({
  patient,
  reportDate,
  clinicId,
  activeClinicianId,
  activeClinicianName,
  onRecordOutreach,
  onSaveMonitoringPlan,
}: OutreachAndPlanDrawerProps) {
  const [timerRunning, setTimerRunning] = useState(false);
  const [elapsedSec, setElapsedSec] = useState(0);
  const [outcome, setOutcome] = useState<"REACHED_PATIENT" | "NO_ANSWER" | "VOICEMAIL">(
    "REACHED_PATIENT"
  );
  const [manualMins, setManualMins] = useState("6");
  const [callNote, setCallNote] = useState("");

  const [cadence, setCadence] = useState<MonitoringPlan["cadence"]>(patient.monitoringPlan.cadence);
  const [selectedMetrics, setSelectedMetrics] = useState<PlanMetricKey[]>(
    patient.monitoringPlan.metrics
  );
  const [coverForOwner, setCoverForOwner] = useState(false);
  const [reassignOwner, setReassignOwner] = useState(false);
  const [planSavedToast, setPlanSavedToast] = useState(false);
  const [planError, setPlanError] = useState<string | null>(null);

  useEffect(() => {
    setTimerRunning(false);
    setElapsedSec(0);
    setCallNote("");
    setCadence(patient.monitoringPlan.cadence);
    setSelectedMetrics(patient.monitoringPlan.metrics);
    setCoverForOwner(false);
    setReassignOwner(false);
    setPlanError(null);
  }, [patient.patientId, patient.monitoringPlan]);

  useEffect(() => {
    if (!timerRunning) return;
    const id = setInterval(() => setElapsedSec((s) => s + 1), 1000);
    return () => clearInterval(id);
  }, [timerRunning]);

  function formatTimer(sec: number) {
    const m = String(Math.floor(sec / 60)).padStart(2, "0");
    const s = String(sec % 60).padStart(2, "0");
    return `${m}:${s}`;
  }

  async function handleLogOutreach(e: React.FormEvent) {
    e.preventDefault();
    const durationSeconds =
      outcome === "REACHED_PATIENT"
        ? elapsedSec > 0
          ? elapsedSec
          : Math.max(60, Number(manualMins || 1) * 60)
        : 0;

    const nextStepText =
      callNote.trim() ||
      (outcome === "REACHED_PATIENT"
        ? "Outreach completed; monitoring plan reviewed."
        : "I-PASS Action: Retry outreach during afternoon shift.");

    const attemptUuid =
      typeof crypto !== "undefined" && "randomUUID" in crypto
        ? crypto.randomUUID()
        : `00000000-0000-4000-8000-${String(Date.now()).padStart(12, "0").slice(-12)}`;

    if (outcome === "REACHED_PATIENT") {
      await postCallLog({
        patientId: patient.patientId,
        clinicianId: activeClinicianId,
        summaryDate: reportDate,
        durationSeconds,
        clinicalNotes: nextStepText,
      });
    } else {
      await postOutreachAttempt({
        attemptId: attemptUuid,
        patientId: patient.patientId,
        clinicId,
        clinicianId: activeClinicianId,
        summaryDate: reportDate,
        outcome,
        nextStep: nextStepText,
      });
    }

    onRecordOutreach(patient.patientId, {
      id: attemptUuid,
      attemptedAtUtc: new Date().toISOString(),
      clinicianName: activeClinicianName,
      outcome,
      durationSeconds,
      nextStep: nextStepText,
    });
    setTimerRunning(false);
    setElapsedSec(0);
    setCallNote("");
  }

  function togglePlanMetric(metricKey: PlanMetricKey) {
    setSelectedMetrics((prev) =>
      prev.includes(metricKey)
        ? prev.length > 1
          ? prev.filter((m) => m !== metricKey)
          : prev
        : [...prev, metricKey]
    );
  }

  async function handleSavePlan(e: React.FormEvent) {
    e.preventDefault();
    setPlanError(null);

    const isDifferentOwner = patient.monitoringPlan.ownerId !== activeClinicianId;
    if (isDifferentOwner && !coverForOwner && !reassignOwner) {
      setPlanError("Check shift-coverage confirmation below to revise a colleague's plan.");
      return;
    }

    await saveBackendMonitoringPlan(patient.patientId, {
      expectedRevision: patient.monitoringPlan.revision,
      effectiveDate: reportDate,
      cadence,
      metrics: selectedMetrics,
      coverForOwner: isDifferentOwner ? coverForOwner || reassignOwner : false,
      reassignOwnerToMe: reassignOwner,
    });

    const nextOwnerId = reassignOwner ? activeClinicianId : patient.monitoringPlan.ownerId;
    const nextOwnerName = reassignOwner ? activeClinicianName : patient.monitoringPlan.ownerName;

    onSaveMonitoringPlan(patient.patientId, {
      revision: patient.monitoringPlan.revision + 1,
      ownerId: nextOwnerId,
      ownerName: nextOwnerName,
      authorId: activeClinicianId,
      authorName: activeClinicianName,
      cadence,
      metrics: selectedMetrics,
      effectiveDate: reportDate,
    });
    setPlanSavedToast(true);
    setTimeout(() => setPlanSavedToast(false), 2200);
  }

  const liveTotalMins =
    patient.rpmTracker.interactiveMinutesMonth + Math.floor(elapsedSec / 60);
  const progressPct = Math.min(100, Math.round((liveTotalMins / 20) * 100));

  return (
    <div className="space-y-4">
      {/* 1. 2026 CMS RPM Billing & Call Timer Card */}
      <section className="rounded-xl border border-silver-200 bg-surface p-4 shadow-clinical">
        <div className="flex items-center justify-between border-b border-silver-200 pb-2.5">
          <div>
            <h3 className="text-sm font-semibold text-slate-900">Outreach &amp; 2026 RPM Timer</h3>
            <p className="font-mono text-[11px] text-slate-500">{patient.phoneE164}</p>
          </div>
          <span
            className={`rounded-full px-2 py-0.5 text-[11px] font-semibold ${
              patient.callStatus === "COMPLETED"
                ? "bg-emerald-50 text-emerald-700 ring-1 ring-emerald-200"
                : patient.callStatus === "PENDING_OUTREACH"
                ? "bg-amber-50 text-amber-800 ring-1 ring-amber-200"
                : "bg-silver-100 text-slate-600"
            }`}
          >
            {patient.callStatus.replace("_", " ")}
          </span>
        </div>

        <div className="mt-3 flex items-center justify-between rounded-lg border border-silver-200 bg-canvas px-3 py-2">
          <div className="flex items-center gap-2">
            <Clock className="h-4 w-4 text-sapphire-700" />
            <span className="font-mono text-lg font-bold tabular-nums text-slate-900">
              {formatTimer(elapsedSec)}
            </span>
          </div>
          <button
            type="button"
            onClick={() => setTimerRunning((r) => !r)}
            className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-semibold text-white transition ${
              timerRunning
                ? "bg-rose-600 hover:bg-rose-700"
                : "bg-sapphire-700 hover:bg-sapphire-800"
            }`}
          >
            {timerRunning ? (
              <>
                <Square className="h-3 w-3" /> Pause Timer
              </>
            ) : (
              <>
                <Play className="h-3 w-3" /> Start Call
              </>
            )}
          </button>
        </div>

        <div className="mt-3">
          <div className="flex items-center justify-between text-[11px]">
            <span className="font-medium text-slate-600">Monthly Interactive Care</span>
            <span className="font-mono font-semibold tabular-nums text-slate-900">
              {liveTotalMins} / 20 mins
            </span>
          </div>
          <div className="mt-1 h-2 w-full overflow-hidden rounded-full bg-silver-100">
            <div
              className="h-full rounded-full bg-sapphire-600 transition-all"
              style={{ width: `${progressPct}%` }}
            />
          </div>
          <div className="mt-1.5 flex flex-wrap items-center justify-between gap-1 font-mono text-[10px] text-slate-500">
            <span>
              Device:{" "}
              {patient.rpmTracker.deviceSupplyCode ??
                (patient.rpmTracker.fdaClearedDevice
                  ? `${patient.rpmTracker.transmittedDays30d}d`
                  : "Unverified / Non-RPM")}
            </span>
            <span>
              Care Mgmt:{" "}
              {liveTotalMins >= 20
                ? "CPT 99457 Met"
                : liveTotalMins >= 10
                ? "CPT 99470 Met"
                : `${10 - liveTotalMins}m to 99470`}
            </span>
          </div>
        </div>

        <form onSubmit={handleLogOutreach} className="mt-3 space-y-2.5 border-t border-silver-200 pt-3 text-xs">
          <div className="grid grid-cols-3 gap-1 rounded-lg border border-silver-200 bg-canvas p-1">
            {(
              [
                { id: "REACHED_PATIENT", label: "Reached" },
                { id: "VOICEMAIL", label: "Voicemail" },
                { id: "NO_ANSWER", label: "No Answer" },
              ] as const
            ).map((opt) => (
              <button
                key={opt.id}
                type="button"
                onClick={() => setOutcome(opt.id)}
                className={`rounded-md py-1 text-[11px] font-medium transition ${
                  outcome === opt.id
                    ? "bg-surface text-sapphire-700 shadow-sm"
                    : "text-slate-600 hover:text-slate-900"
                }`}
              >
                {opt.label}
              </button>
            ))}
          </div>

          {outcome === "REACHED_PATIENT" && elapsedSec === 0 && (
            <div className="flex items-center justify-between gap-2">
              <label className="text-slate-600">Call duration (mins):</label>
              <input
                type="number"
                min={1}
                max={120}
                value={manualMins}
                onChange={(e) => setManualMins(e.target.value)}
                className="w-20 rounded-md border border-silver-300 px-2 py-1 text-right font-mono tabular-nums"
              />
            </div>
          )}

          <textarea
            rows={2}
            value={callNote}
            onChange={(e) => setCallNote(e.target.value)}
            placeholder={
              outcome === "REACHED_PATIENT"
                ? "Clinical call outcome & guidance..."
                : "I-PASS next-step instruction for covering shift..."
            }
            className="w-full rounded-lg border border-silver-300 px-2.5 py-1.5 text-xs text-slate-800 focus:border-sapphire-600 focus:outline-none"
          />

          <button
            type="submit"
            className="flex w-full items-center justify-center gap-1.5 rounded-lg bg-slate-900 py-2 text-xs font-semibold text-white transition hover:bg-slate-800"
          >
            {outcome === "REACHED_PATIENT" ? (
              <>
                <PhoneCall className="h-3.5 w-3.5" /> Complete Outreach &amp; Accrue Mins
              </>
            ) : (
              <>
                <PhoneMissed className="h-3.5 w-3.5" /> Log I-PASS Attempt (0 RPM Mins)
              </>
            )}
          </button>
        </form>

        {patient.outreachHistory.length > 0 && (
          <div className="mt-3 space-y-1.5 border-t border-silver-200 pt-2.5">
            <div className="text-[11px] font-semibold text-slate-700">Recent Outreach Trail</div>
            {patient.outreachHistory.map((item) => (
              <div key={item.id} className="rounded-md bg-canvas p-2 text-[11px] text-slate-700">
                <div className="flex items-center justify-between font-mono text-[10px] text-slate-500">
                  <span>{item.clinicianName}</span>
                  <span>{item.outcome.replace("_", " ")}</span>
                </div>
                <p className="mt-0.5">{item.nextStep}</p>
              </div>
            ))}
          </div>
        )}
      </section>

      {/* 2. Monitoring Plan Card */}
      <section className="rounded-xl border border-silver-200 bg-surface p-4 shadow-clinical">
        <div className="flex items-center justify-between border-b border-silver-200 pb-2">
          <div>
            <h3 className="text-sm font-semibold text-slate-900">Monitoring Plan</h3>
            <p className="text-[11px] text-slate-500">
              Rev {patient.monitoringPlan.revision} · Owner: {patient.monitoringPlan.ownerName}
            </p>
          </div>
          <ShieldCheck className="h-4 w-4 text-sapphire-700" />
        </div>

        {patient.monitoringPlan.authorId &&
          patient.monitoringPlan.ownerId !== patient.monitoringPlan.authorId && (
            <div className="mt-2 rounded-md border border-sapphire-100 bg-sapphire-50 px-2.5 py-1 text-[11px] text-sapphire-800">
              Last covered by {patient.monitoringPlan.authorName} (Primary owner preserved)
            </div>
          )}

        <form onSubmit={handleSavePlan} className="mt-3 space-y-2.5 text-xs">
          <div>
            <label className="block text-[11px] font-medium text-slate-600">Review Cadence</label>
            <select
              value={cadence}
              onChange={(e) => setCadence(e.target.value as MonitoringPlan["cadence"])}
              className="mt-1 w-full rounded-md border border-silver-300 bg-white px-2.5 py-1.5 font-medium text-slate-800"
            >
              <option value="daily">Daily Morning Rounds</option>
              <option value="weekly">Weekly Summary</option>
              <option value="monthly">Monthly Check-In</option>
            </select>
          </div>

          <div>
            <span className="block text-[11px] font-medium text-slate-600">Tracked Signals</span>
            <div className="mt-1.5 flex flex-wrap gap-1.5">
              {ALL_PLAN_METRICS.map((m) => {
                const active = selectedMetrics.includes(m.key);
                return (
                  <button
                    key={m.key}
                    type="button"
                    onClick={() => togglePlanMetric(m.key)}
                    className={`rounded-md border px-2 py-1 text-[11px] font-medium transition ${
                      active
                        ? "border-sapphire-600 bg-sapphire-50 text-sapphire-800"
                        : "border-silver-200 bg-canvas text-slate-600 hover:bg-silver-100"
                    }`}
                  >
                    {m.label}
                  </button>
                );
              })}
            </div>
          </div>

          {patient.monitoringPlan.ownerId !== activeClinicianId && (
            <div className="space-y-1.5 rounded-lg border border-silver-200 bg-canvas p-2.5 text-[11px] text-slate-700">
              <label className="flex items-center gap-2">
                <input
                  type="checkbox"
                  checked={coverForOwner}
                  onChange={(e) => setCoverForOwner(e.target.checked)}
                  className="rounded border-silver-300 text-sapphire-700"
                />
                Cover shift for {patient.monitoringPlan.ownerName} (preserve owner)
              </label>
              <label className="flex items-center gap-2">
                <input
                  type="checkbox"
                  checked={reassignOwner}
                  onChange={(e) => setReassignOwner(e.target.checked)}
                  className="rounded border-silver-300 text-sapphire-700"
                />
                Reassign primary plan ownership to me
              </label>
            </div>
          )}

          {planError && <p className="text-[11px] font-medium text-rose-700">{planError}</p>}

          <button
            type="submit"
            className="flex w-full items-center justify-center gap-1.5 rounded-lg border border-sapphire-700 bg-sapphire-50 py-1.5 text-xs font-semibold text-sapphire-700 transition hover:bg-sapphire-700 hover:text-white"
          >
            {planSavedToast ? (
              <>
                <CheckCircle2 className="h-3.5 w-3.5" /> Saved Revision{" "}
                {patient.monitoringPlan.revision}
              </>
            ) : (
              `Save Plan Revision ${patient.monitoringPlan.revision + 1}`
            )}
          </button>
        </form>
      </section>
    </div>
  );
}
