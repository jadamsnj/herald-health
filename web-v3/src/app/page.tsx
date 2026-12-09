"use client";

import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  AlertTriangle,
  Calendar,
  ChevronRight,
  Layers,
  Printer,
  Search,
  SlidersHorizontal,
  X,
} from "lucide-react";
import { TopCommandBar } from "@/components/TopCommandBar";
import { TelemetryPod } from "@/components/TelemetryPod";
import { ClinicalBriefCard } from "@/components/ClinicalBriefCard";
import { SpotVitalsPanel } from "@/components/SpotVitalsPanel";
import { OutreachAndPlanDrawer } from "@/components/OutreachAndPlanDrawer";
import { ScheduledVisitsView } from "@/components/ScheduledVisitsView";
import { PatientVisitShareModal } from "@/components/PatientVisitShareModal";
import { BackendConnectionState, loadClinicWorkspace } from "@/lib/api";
import { INITIAL_COHORT_PATIENTS } from "@/lib/mockCohortData";
import {
  FhirAppointmentStatus,
  LayoutVariant,
  MonitoringPlan,
  OutreachAttemptItem,
  PatientRecord,
  SpotMeasurement,
} from "@/lib/types";

type PrimaryMode = "morning_rounds" | "scheduled_visits";
type QueueFilter = "priority" | "my_patients" | "pending_outreach" | "data_gaps";

const ACTIVE_CLINICIAN_ID = "dr_patel_01";
const ACTIVE_CLINICIAN_NAME = "Dr. Arjun Patel, MD";

export default function HeraldCommandCenterPage() {
  const [reportDate, setReportDate] = useState("2026-12-01");
  const [patients, setPatients] = useState<PatientRecord[]>(INITIAL_COHORT_PATIENTS);
  const [backend, setBackend] = useState<BackendConnectionState>({
    connected: false,
    origin: "Offline Preview",
    modeLabel: "Offline Seeded Preview",
    clinicianId: ACTIVE_CLINICIAN_ID,
    clinicianName: ACTIVE_CLINICIAN_NAME,
    clinicId: "clinic_sj_sports_med",
    clinicName: "South Jersey Sports & Primary Care",
  });

  const [primaryMode, setPrimaryMode] = useState<PrimaryMode>("morning_rounds");
  const [queueFilter, setQueueFilter] = useState<QueueFilter>("priority");
  const [searchQuery, setSearchQuery] = useState("");
  const [selectedPatientId, setSelectedPatientId] = useState<string>("pat_02_acute");

  // Split-Screen EHR Companion mode + slide-over drawer
  const [splitEhrMode, setSplitEhrMode] = useState(false);
  const [splitDrawerOpen, setSplitDrawerOpen] = useState(false);

  // A/B Chart Hierarchy Benchmarking ("trends_first" default vs "brief_first")
  const [layoutVariant, setLayoutVariant] = useState<LayoutVariant>("trends_first");
  const chartOpenedAtRef = useRef<number>(Date.now());
  const [lastActionLatencySec, setLastActionLatencySec] = useState<string | null>(null);

  // Modals: Exam-Room Patient Visit Share & I-PASS Shift Handoff
  const [visitShareOpen, setVisitShareOpen] = useState(false);
  const [handoffModalOpen, setHandoffModalOpen] = useState(false);

  useEffect(() => {
    let cancelled = false;
    loadClinicWorkspace(reportDate).then((res) => {
      if (!cancelled) {
        setPatients(res.patients);
        setBackend(res.backend);
      }
    });
    return () => {
      cancelled = true;
    };
  }, [reportDate]);

  const filteredQueue = useMemo(() => {
    return patients
      .filter((p) => {
        if (
          searchQuery.trim() &&
          !p.fullName.toLowerCase().includes(searchQuery.toLowerCase()) &&
          !p.tags.some((t) => t.toLowerCase().includes(searchQuery.toLowerCase()))
        ) {
          return false;
        }
        if (queueFilter === "my_patients") {
          return p.assignedClinicianId === backend.clinicianId;
        }
        if (queueFilter === "pending_outreach") {
          return (
            (p.tier === "ACTION_REQUIRED" || p.tier === "WATCH_LIST") &&
            p.callStatus === "PENDING_OUTREACH"
          );
        }
        if (queueFilter === "data_gaps") {
          return (
            p.tier === "MISSING_SYNC" ||
            p.tier === "INSUFFICIENT_DATA" ||
            p.tier === "UNSCORED"
          );
        }
        return true;
      })
      .sort((a, b) => b.priorityScore - a.priorityScore);
  }, [patients, queueFilter, searchQuery]);

  const selectedPatient = useMemo(
    () => patients.find((p) => p.patientId === selectedPatientId) || patients[0],
    [patients, selectedPatientId]
  );

  const selectPatientWithTimer = useCallback((pid: string) => {
    setSelectedPatientId(pid);
    chartOpenedAtRef.current = Date.now();
  }, []);

  const recordBenchmarkAction = useCallback((_actionName: string) => {
    const elapsed = ((Date.now() - chartOpenedAtRef.current) / 1000).toFixed(1);
    setLastActionLatencySec(elapsed);
  }, []);

  // Keyboard-first navigation (J/K, S, V, B)
  useEffect(() => {
    function onKeyDown(e: KeyboardEvent) {
      const tag = (e.target as HTMLElement | null)?.tagName;
      if (tag === "INPUT" || tag === "TEXTAREA" || tag === "SELECT") return;

      if (e.key === "j" || e.key === "J") {
        const list = primaryMode === "morning_rounds" ? filteredQueue : patients.filter((p) => p.appointment);
        const idx = list.findIndex((p) => p.patientId === selectedPatient.patientId);
        if (idx >= 0 && idx < list.length - 1) {
          selectPatientWithTimer(list[idx + 1].patientId);
        }
      } else if (e.key === "k" || e.key === "K") {
        const list = primaryMode === "morning_rounds" ? filteredQueue : patients.filter((p) => p.appointment);
        const idx = list.findIndex((p) => p.patientId === selectedPatient.patientId);
        if (idx > 0) {
          selectPatientWithTimer(list[idx - 1].patientId);
        }
      } else if (e.key === "s" || e.key === "S") {
        setSplitEhrMode((v) => !v);
      } else if (e.key === "v" || e.key === "V") {
        setVisitShareOpen((v) => !v);
      } else if (e.key === "b" || e.key === "B") {
        setLayoutVariant((v) => (v === "trends_first" ? "brief_first" : "trends_first"));
      }
    }
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [filteredQueue, patients, primaryMode, selectPatientWithTimer, selectedPatient.patientId]);

  function handleAddSpotVital(patientId: string, created: SpotMeasurement) {
    setPatients((prev) =>
      prev.map((p) =>
        p.patientId === patientId
          ? { ...p, spotMeasurements: [created, ...p.spotMeasurements] }
          : p
      )
    );
    recordBenchmarkAction("add_spot_vital");
  }

  function handleRecordOutreach(patientId: string, item: OutreachAttemptItem) {
    setPatients((prev) =>
      prev.map((p) => {
        if (p.patientId !== patientId) return p;
        const addedMins = Math.floor((item.durationSeconds || 0) / 60);
        const nextMins = p.rpmTracker.interactiveMinutesMonth + addedMins;
        return {
          ...p,
          callStatus: item.outcome === "REACHED_PATIENT" ? "COMPLETED" : "PENDING_OUTREACH",
          outreachHistory: [item, ...p.outreachHistory],
          rpmTracker: {
            ...p.rpmTracker,
            interactiveMinutesMonth: nextMins,
            careMgmtCode:
              nextMins >= 20 ? "CPT_99457" : nextMins >= 10 ? "CPT_99470" : null,
            minutesNeededFor99457: Math.max(0, 20 - nextMins),
          },
        };
      })
    );
    recordBenchmarkAction("record_outreach");
  }

  function handleSaveMonitoringPlan(patientId: string, nextPlan: MonitoringPlan) {
    setPatients((prev) =>
      prev.map((p) => (p.patientId === patientId ? { ...p, monitoringPlan: nextPlan } : p))
    );
    recordBenchmarkAction("save_plan");
  }

  function handleUpdateAppointmentStatus(patientId: string, fhirStatus: FhirAppointmentStatus) {
    setPatients((prev) =>
      prev.map((p) =>
        p.patientId === patientId && p.appointment
          ? { ...p, appointment: { ...p.appointment, fhirStatus } }
          : p
      )
    );
  }

  function handleAttachCsvSchedule(
    rows: Array<{ patientId: string; timeLabel: string; visitType: string; room: string }>
  ) {
    setPatients((prev) =>
      prev.map((p) => {
        const hit = rows.find((r) => r.patientId === p.patientId);
        if (!hit) return p;
        return {
          ...p,
          appointment: {
            appointmentId: `csv_${p.patientId}`,
            scheduledTimeLabel: hit.timeLabel,
            scheduledStartIso: `${reportDate}T14:30:00-05:00`,
            durationMins: 20,
            visitType: hit.visitType,
            fhirStatus: "booked",
            room: hit.room,
            clinicianId: ACTIVE_CLINICIAN_ID,
            clinicianName: ACTIVE_CLINICIAN_NAME,
            reasonForVisit: "Imported from front-desk schedule CSV.",
          },
        };
      })
    );
  }

  const counts = useMemo(() => {
    return {
      actionRequired: patients.filter((p) => p.tier === "ACTION_REQUIRED").length,
      watchList: patients.filter((p) => p.tier === "WATCH_LIST").length,
      stable: patients.filter((p) => p.tier === "STABLE").length,
      scheduledToday: patients.filter((p) => p.appointment).length,
    };
  }, [patients]);

  return (
    <div className="min-h-screen bg-canvas">
      <TopCommandBar
        reportDate={reportDate}
        onReportDateChange={setReportDate}
        splitEhrMode={splitEhrMode}
        onToggleSplitEhr={() => setSplitEhrMode((v) => !v)}
        onOpenVisitShare={() => setVisitShareOpen(true)}
        onOpenShiftHandoff={() => setHandoffModalOpen(true)}
        backend={backend}
      />

      <main
        className={`mx-auto px-4 py-4 transition-all ${
          splitEhrMode ? "max-w-[820px]" : "max-w-[1680px]"
        }`}
      >
        {/* Top Rhythm Bar: Morning Rounds vs Today's Scheduled Visits + Cohort Summary Pills */}
        <div className="mb-4 flex flex-wrap items-center justify-between gap-3 rounded-xl border border-silver-200 bg-surface px-4 py-2.5 shadow-clinical">
          <div className="flex items-center gap-1.5 rounded-lg border border-silver-200 bg-canvas p-1">
            <button
              type="button"
              onClick={() => setPrimaryMode("morning_rounds")}
              className={`flex items-center gap-2 rounded-md px-3 py-1.5 text-xs font-semibold transition ${
                primaryMode === "morning_rounds"
                  ? "bg-sapphire-700 text-white shadow-sm"
                  : "text-slate-700 hover:bg-white"
              }`}
            >
              <AlertTriangle className="h-3.5 w-3.5" />
              <span>7:00 AM Morning Rounds</span>
              <span className="rounded bg-white/20 px-1.5 py-0.5 font-mono text-[10px]">
                {counts.actionRequired + counts.watchList}
              </span>
            </button>

            <button
              type="button"
              onClick={() => setPrimaryMode("scheduled_visits")}
              className={`flex items-center gap-2 rounded-md px-3 py-1.5 text-xs font-semibold transition ${
                primaryMode === "scheduled_visits"
                  ? "bg-sapphire-700 text-white shadow-sm"
                  : "text-slate-700 hover:bg-white"
              }`}
            >
              <Calendar className="h-3.5 w-3.5" />
              <span>Today&apos;s Scheduled Visits</span>
              <span className="rounded bg-sapphire-100 px-1.5 py-0.5 font-mono text-[10px] text-sapphire-800">
                {counts.scheduledToday}
              </span>
            </button>
          </div>

          <div className="flex flex-wrap items-center gap-2 text-xs">
            <span className="rounded-md border border-rose-200 bg-rose-50 px-2.5 py-1 font-mono font-semibold text-rose-800">
              {counts.actionRequired} Action Required
            </span>
            <span className="rounded-md border border-amber-200 bg-amber-50 px-2.5 py-1 font-mono font-semibold text-amber-800">
              {counts.watchList} Watch List
            </span>
            <span className="rounded-md border border-silver-200 bg-canvas px-2.5 py-1 font-mono text-slate-600">
              {counts.stable} Stable Suppressed
            </span>

            {/* A/B Hierarchy Switcher */}
            <button
              type="button"
              onClick={() =>
                setLayoutVariant((v) =>
                  v === "trends_first" ? "brief_first" : "trends_first"
                )
              }
              className="inline-flex items-center gap-1.5 rounded-md border border-silver-200 bg-surface px-2.5 py-1 text-[11px] font-medium text-slate-700 hover:bg-silver-100"
              title="Toggle A/B Chart Hierarchy (Shortcut: B)"
            >
              <Layers className="h-3.5 w-3.5 text-sapphire-700" />
              <span>
                Layout:{" "}
                {layoutVariant === "trends_first" ? "A · Trends First" : "B · Brief First"}
              </span>
              {lastActionLatencySec && (
                <span className="rounded bg-sapphire-50 px-1 font-mono text-[10px] text-sapphire-700">
                  {lastActionLatencySec}s
                </span>
              )}
            </button>
          </div>
        </div>

        {/* Split-Screen Compact Patient Switcher Bar */}
        {splitEhrMode && (
          <div className="mb-3 flex flex-wrap items-center justify-between gap-2 rounded-xl border border-sapphire-200 bg-sapphire-50/70 px-3.5 py-2.5">
            <div className="flex items-center gap-2">
              <span className="text-xs font-semibold text-sapphire-900">EHR Companion Queue:</span>
              <select
                value={selectedPatient.patientId}
                onChange={(e) => selectPatientWithTimer(e.target.value)}
                className="rounded-lg border border-sapphire-300 bg-white px-2.5 py-1 text-xs font-semibold text-slate-900"
              >
                {patients.map((p) => (
                  <option key={p.patientId} value={p.patientId}>
                    [{p.tier === "ACTION_REQUIRED" ? `ACT ${p.priorityScore}` : p.tier}] {p.fullName}
                    {p.appointment ? ` · Visit ${p.appointment.scheduledTimeLabel}` : ""}
                  </option>
                ))}
              </select>
            </div>

            <button
              type="button"
              onClick={() => setSplitDrawerOpen(true)}
              className="inline-flex items-center gap-1 rounded-lg bg-sapphire-700 px-3 py-1.5 text-xs font-semibold text-white hover:bg-sapphire-800"
            >
              <SlidersHorizontal className="h-3.5 w-3.5" />
              Log Call / Edit Plan
            </button>
          </div>
        )}

        {/* Main Responsive Command Grid */}
        <div
          className={`grid gap-4 ${
            splitEhrMode
              ? "grid-cols-1"
              : "grid-cols-1 lg:grid-cols-12"
          }`}
        >
          {/* LEFT PANE: Priority Worklist OR Today's Scheduled Visits */}
          {!splitEhrMode && (
            <aside className="space-y-3 lg:col-span-3">
              {primaryMode === "scheduled_visits" ? (
                <ScheduledVisitsView
                  patients={patients}
                  selectedPatientId={selectedPatient.patientId}
                  onSelectPatient={selectPatientWithTimer}
                  onOpenVisitShare={(pid) => {
                    selectPatientWithTimer(pid);
                    setVisitShareOpen(true);
                  }}
                  onUpdateAppointmentStatus={handleUpdateAppointmentStatus}
                  onAttachCsvSchedule={handleAttachCsvSchedule}
                />
              ) : (
                <div className="rounded-xl border border-silver-200 bg-surface p-3 shadow-clinical">
                  <div className="relative">
                    <Search className="pointer-events-none absolute left-2.5 top-2.5 h-3.5 w-3.5 text-slate-400" />
                    <input
                      type="text"
                      value={searchQuery}
                      onChange={(e) => setSearchQuery(e.target.value)}
                      placeholder="Filter name or cohort tag..."
                      className="w-full rounded-lg border border-silver-200 bg-canvas py-1.5 pl-8 pr-3 text-xs text-slate-800 focus:border-sapphire-600 focus:bg-white focus:outline-none"
                    />
                  </div>

                  {/* Queue Scope Pills */}
                  <div className="mt-2 grid grid-cols-2 gap-1 text-[11px]">
                    {(
                      [
                        { id: "priority", label: "All Priority" },
                        { id: "my_patients", label: "My Patients" },
                        { id: "pending_outreach", label: "Pending Call" },
                        { id: "data_gaps", label: "Data Gaps" },
                      ] as const
                    ).map((tab) => (
                      <button
                        key={tab.id}
                        type="button"
                        onClick={() => setQueueFilter(tab.id)}
                        className={`rounded-md px-2 py-1 font-medium transition ${
                          queueFilter === tab.id
                            ? "bg-sapphire-50 text-sapphire-700 ring-1 ring-sapphire-200"
                            : "bg-canvas text-slate-600 hover:bg-silver-100"
                        }`}
                      >
                        {tab.label}
                      </button>
                    ))}
                  </div>

                  {/* Ranked Patient Cards */}
                  <div className="mt-3 space-y-2">
                    {filteredQueue.map((p) => {
                      const selected = p.patientId === selectedPatient.patientId;
                      return (
                        <button
                          key={p.patientId}
                          type="button"
                          onClick={() => selectPatientWithTimer(p.patientId)}
                          className={`w-full rounded-xl border p-2.5 text-left transition ${
                            selected
                              ? "border-sapphire-600 bg-sapphire-50/70 shadow-sm"
                              : "border-silver-200 bg-surface hover:border-silver-300"
                          }`}
                        >
                          <div className="flex items-center justify-between gap-2">
                            <span className="text-sm font-semibold text-slate-900">
                              {p.fullName}{" "}
                              <span className="text-xs font-normal text-slate-500">
                                {p.age}y
                              </span>
                            </span>
                            <span
                              className={`rounded px-1.5 py-0.5 font-mono text-[11px] font-bold tabular-nums ${
                                p.tier === "ACTION_REQUIRED"
                                  ? "bg-rose-100 text-rose-800"
                                  : p.tier === "WATCH_LIST"
                                  ? "bg-amber-100 text-amber-800"
                                  : p.tier === "STABLE"
                                  ? "bg-emerald-100 text-emerald-800"
                                  : "bg-silver-100 text-slate-600"
                              }`}
                            >
                              {p.priorityScore > 0 ? p.priorityScore : p.tier.slice(0, 6)}
                            </span>
                          </div>

                          <p className="mt-1 line-clamp-1 text-[11px] text-slate-600">
                            {p.headlineSummary}
                          </p>

                          <div className="mt-2 flex flex-wrap items-center justify-between gap-1 text-[10px] text-slate-500">
                            <span className="font-mono">{p.primaryDeviceLabel}</span>
                            <div className="flex items-center gap-1">
                              {p.appointment && (
                                <span className="rounded bg-sapphire-100 px-1.5 py-0.5 font-mono font-semibold text-sapphire-800">
                                  Visit {p.appointment.scheduledTimeLabel}
                                </span>
                              )}
                              {p.streakDays >= 2 && (
                                <span className="rounded bg-rose-50 px-1.5 py-0.5 font-mono font-medium text-rose-700">
                                  {p.streakDays}d streak
                                </span>
                              )}
                              <ChevronRight className="h-3 w-3 text-slate-400" />
                            </div>
                          </div>
                        </button>
                      );
                    })}
                  </div>
                </div>
              )}
            </aside>
          )}

          {/* CENTER PANE: Patient Header + A/B Chart Workspace + Spot Measurements */}
          <div className={`space-y-4 ${splitEhrMode ? "" : "lg:col-span-6"}`}>
            {/* Patient Clinical Header Card */}
            <div className="rounded-xl border border-silver-200 bg-surface p-4 shadow-clinical">
              <div className="flex flex-wrap items-start justify-between gap-3">
                <div>
                  <div className="flex flex-wrap items-center gap-2">
                    <h1 className="text-lg font-bold tracking-tight text-slate-900">
                      {selectedPatient.fullName}
                    </h1>
                    <span className="font-mono text-xs text-slate-500">
                      {selectedPatient.age}y · ID {selectedPatient.patientId}
                    </span>
                    <span
                      className={`rounded-full px-2.5 py-0.5 font-mono text-[11px] font-bold ${
                        selectedPatient.tier === "ACTION_REQUIRED"
                          ? "bg-rose-100 text-rose-800"
                          : selectedPatient.tier === "WATCH_LIST"
                          ? "bg-amber-100 text-amber-800"
                          : selectedPatient.tier === "STABLE"
                          ? "bg-emerald-100 text-emerald-800"
                          : "bg-silver-100 text-slate-700"
                      }`}
                    >
                      {selectedPatient.tier} · {selectedPatient.priorityScore}/100
                    </span>
                  </div>
                  <div className="mt-1.5 flex flex-wrap items-center gap-1.5">
                    <span className="text-xs text-slate-600">
                      Clinician: <strong>{selectedPatient.assignedClinicianName}</strong>
                    </span>
                    {selectedPatient.tags.map((tag) => (
                      <span
                        key={tag}
                        className="rounded border border-silver-200 bg-canvas px-2 py-0.5 text-[11px] text-slate-600"
                      >
                        {tag}
                      </span>
                    ))}
                  </div>
                </div>

                {selectedPatient.appointment && (
                  <div className="rounded-lg border border-sapphire-200 bg-sapphire-50 px-3 py-1.5 text-right">
                    <div className="font-mono text-xs font-bold text-sapphire-800">
                      Today {selectedPatient.appointment.scheduledTimeLabel} ·{" "}
                      {selectedPatient.appointment.room}
                    </div>
                    <div className="text-[11px] text-sapphire-700">
                      {selectedPatient.appointment.visitType} (
                      {selectedPatient.appointment.fhirStatus})
                    </div>
                  </div>
                )}
              </div>
            </div>

            {/* A/B Testable Hierarchy: Variant A (Trends First) vs Variant B (Brief First) */}
            {layoutVariant === "trends_first" ? (
              <>
                <TelemetryPod patient={selectedPatient} />
                <ClinicalBriefCard
                  patient={selectedPatient}
                  reportDate={reportDate}
                  onActionRecorded={recordBenchmarkAction}
                />
              </>
            ) : (
              <>
                <ClinicalBriefCard
                  patient={selectedPatient}
                  reportDate={reportDate}
                  onActionRecorded={recordBenchmarkAction}
                />
                <TelemetryPod patient={selectedPatient} />
              </>
            )}

            <SpotVitalsPanel
              patient={selectedPatient}
              onAddSpotVital={handleAddSpotVital}
            />
          </div>

          {/* RIGHT PANE: Outreach Timer, RPM Billing & Covering Monitoring Plan */}
          {!splitEhrMode && (
            <aside className="lg:col-span-3">
              <OutreachAndPlanDrawer
                patient={selectedPatient}
                reportDate={reportDate}
                clinicId={backend.clinicId}
                activeClinicianId={backend.clinicianId}
                activeClinicianName={backend.clinicianName}
                onRecordOutreach={handleRecordOutreach}
                onSaveMonitoringPlan={handleSaveMonitoringPlan}
              />
            </aside>
          )}
        </div>
      </main>

      {/* Slide-Over Outreach Drawer when Split-Screen EHR Mode is active */}
      {splitEhrMode && splitDrawerOpen && (
        <div className="fixed inset-0 z-40 flex justify-end bg-slate-950/40 backdrop-blur-sm">
          <div className="h-full w-full max-w-md overflow-y-auto bg-canvas p-4 shadow-2xl">
            <div className="mb-3 flex items-center justify-between">
              <h2 className="text-sm font-bold text-slate-900">
                Outreach &amp; Plan — {selectedPatient.fullName}
              </h2>
              <button
                type="button"
                onClick={() => setSplitDrawerOpen(false)}
                className="rounded-lg border border-silver-200 bg-surface p-1.5 text-slate-600"
              >
                <X className="h-4 w-4" />
              </button>
            </div>
            <OutreachAndPlanDrawer
              patient={selectedPatient}
              reportDate={reportDate}
              clinicId={backend.clinicId}
              activeClinicianId={backend.clinicianId}
              activeClinicianName={backend.clinicianName}
              onRecordOutreach={handleRecordOutreach}
              onSaveMonitoringPlan={handleSaveMonitoringPlan}
            />
          </div>
        </div>
      )}

      {/* Privacy-Safe Exam-Room Patient Visit Share Modal */}
      {visitShareOpen && (
        <PatientVisitShareModal
          patient={selectedPatient}
          reportDate={reportDate}
          onClose={() => setVisitShareOpen(false)}
        />
      )}

      {/* AHRQ I-PASS Shift Handoff Modal */}
      {handoffModalOpen && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/60 p-4">
          <div className="max-h-[88vh] w-full max-w-3xl overflow-y-auto rounded-2xl border border-silver-200 bg-surface p-6 shadow-2xl">
            <div className="flex items-center justify-between border-b border-silver-200 pb-3">
              <div>
                <h2 className="text-base font-bold text-slate-900">
                  AHRQ I-PASS Clinical Shift Handoff ({reportDate})
                </h2>
                <p className="text-xs text-slate-500">
                  Outstanding outreach, covering instructions, and unresolved sync gaps.
                </p>
              </div>
              <div className="flex items-center gap-2">
                <button
                  type="button"
                  onClick={() => window.print()}
                  className="inline-flex items-center gap-1 rounded-lg border border-silver-200 bg-canvas px-3 py-1.5 text-xs font-semibold text-slate-700"
                >
                  <Printer className="h-3.5 w-3.5" /> Print
                </button>
                <button
                  type="button"
                  onClick={() => setHandoffModalOpen(false)}
                  className="rounded-lg bg-slate-900 px-3 py-1.5 text-xs font-semibold text-white"
                >
                  Close
                </button>
              </div>
            </div>

            <div className="mt-4 space-y-3 text-xs">
              {patients
                .filter(
                  (p) =>
                    p.callStatus === "PENDING_OUTREACH" ||
                    p.tier === "MISSING_SYNC"
                )
                .map((p) => (
                  <div
                    key={p.patientId}
                    className="rounded-xl border border-silver-200 bg-canvas p-3.5"
                  >
                    <div className="flex items-center justify-between font-semibold text-slate-900">
                      <span>
                        {p.fullName} ({p.patientId}) — Owner: {p.assignedClinicianName}
                      </span>
                      <span className="font-mono text-sapphire-700">{p.tier}</span>
                    </div>
                    <p className="mt-1 text-slate-700">{p.headlineSummary}</p>
                    {p.outreachHistory[0] && (
                      <p className="mt-1.5 rounded bg-amber-50 px-2.5 py-1 font-medium text-amber-900">
                        Action List: {p.outreachHistory[0].nextStep}
                      </p>
                    )}
                  </div>
                ))}
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
