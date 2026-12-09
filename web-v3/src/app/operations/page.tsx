"use client";

import React, { useCallback, useEffect, useState } from "react";
import { Check, Copy, Link2, ShieldCheck, UserPlus, Watch } from "lucide-react";
import { TopCommandBar } from "@/components/TopCommandBar";
import {
  createPatientInvitation,
  fetchOperationsWorkspace,
  setPreferredTomorrowProvider,
} from "@/lib/api";
import { INITIAL_COHORT_PATIENTS } from "@/lib/mockCohortData";
import { OperationsSummaryResponse } from "@/lib/types";

export default function OperationsPage() {
  const [reportDate, setReportDate] = useState("2026-12-01");
  const [opsData, setOpsData] = useState<OperationsSummaryResponse | null>(null);
  const [liveConnected, setLiveConnected] = useState(false);

  // Invitation Form (supports existing patient OR new adult enrollment)
  const [inviteMode, setInviteMode] = useState<"existing" | "new_patient">("existing");
  const [invitePatientId, setInvitePatientId] = useState("pat_08_nosync");
  const [newFullName, setNewFullName] = useState("");
  const [newAge, setNewAge] = useState("38");
  const [newPhone, setNewPhone] = useState("+18565550199");
  const [sendSms, setSendSms] = useState(false);

  const [generatedLink, setGeneratedLink] = useState<string | null>(null);
  const [inviteStatus, setInviteStatus] = useState<string | null>(null);
  const [copied, setCopied] = useState(false);
  const [busy, setBusy] = useState(false);

  const refreshOps = useCallback(async () => {
    try {
      const data = await fetchOperationsWorkspace();
      setOpsData(data);
      setLiveConnected(true);
      if (data.patients.length > 0 && !data.patients.some((p) => p.id === invitePatientId)) {
        setInvitePatientId(data.patients[0].id);
      }
    } catch {
      setLiveConnected(false);
    }
  }, [invitePatientId]);

  useEffect(() => {
    refreshOps();
  }, [refreshOps]);

  async function handleCreateInvite(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setInviteStatus(null);
    setGeneratedLink(null);

    try {
      const res =
        inviteMode === "existing"
          ? await createPatientInvitation({ patient_id: invitePatientId, send_sms: sendSms })
          : await createPatientInvitation({
              full_name: newFullName.trim(),
              age: Number(newAge),
              phone_e164: newPhone.trim(),
              send_sms: sendSms,
            });

      setGeneratedLink(res.invite_url);
      setInviteStatus(
        res.delivery === "queued"
          ? "Invitation queued for SMS delivery."
          : "24-hour single-use invitation created in PostgreSQL. Open in an incognito window to test /connect."
      );
      await refreshOps();
    } catch (err) {
      setInviteStatus(
        err instanceof Error
          ? err.message
          : "FastAPI backend on port 8002 is not reachable. Start Uvicorn to mint real invitations."
      );
    } finally {
      setBusy(false);
    }
  }

  async function handleCopyInvite() {
    if (!generatedLink) return;
    await navigator.clipboard.writeText(generatedLink);
    setCopied(true);
    setTimeout(() => setCopied(false), 1800);
  }

  async function handlePreferProvider(patientId: string, provider: string) {
    try {
      const res = await setPreferredTomorrowProvider(patientId, provider);
      setInviteStatus(
        `${res.provider} will be preferred for ${patientId} starting ${res.effective}.`
      );
      await refreshOps();
    } catch (err) {
      setInviteStatus(err instanceof Error ? err.message : "Could not update preferred source.");
    }
  }

  const patientOptions =
    opsData?.patients && opsData.patients.length > 0
      ? opsData.patients
      : INITIAL_COHORT_PATIENTS.map((p) => ({
          id: p.patientId,
          name: `${p.fullName} (${p.patientId})`,
        }));

  return (
    <div className="min-h-screen bg-canvas">
      <TopCommandBar reportDate={reportDate} onReportDateChange={setReportDate} />

      <main className="mx-auto max-w-[1440px] space-y-5 px-4 py-5">
        {/* 1. Real Single-Use Private Patient Invitation Generator */}
        <section className="rounded-xl border border-silver-200 bg-surface p-5 shadow-clinical">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div>
              <h1 className="text-base font-bold text-slate-900">
                Patient Onboarding Invitations &amp; Readiness
              </h1>
              <p className="text-xs text-slate-500">
                Calls <code className="font-mono">POST /api/v1/onboarding/invite</code> to mint a
                hashed 24-hour single-use <code className="font-mono">/connect#token=...</code>{" "}
                link.
              </p>
            </div>
            <span
              className={`inline-flex items-center gap-1.5 rounded-full border px-3 py-1 text-xs font-medium ${
                liveConnected
                  ? "border-emerald-200 bg-emerald-50 text-emerald-800"
                  : "border-amber-200 bg-amber-50 text-amber-800"
              }`}
            >
              <ShieldCheck className="h-3.5 w-3.5" />
              {liveConnected
                ? `FastAPI Operations Live · ${opsData?.enrolled_patients ?? 0} Enrolled`
                : "Offline Preview — Start FastAPI (:8002) for Live Invites"}
            </span>
          </div>

          <form onSubmit={handleCreateInvite} className="mt-4 space-y-3 text-xs">
            <div className="flex items-center gap-2">
              <button
                type="button"
                onClick={() => setInviteMode("existing")}
                className={`rounded-lg border px-3 py-1.5 font-medium ${
                  inviteMode === "existing"
                    ? "border-sapphire-600 bg-sapphire-50 text-sapphire-800"
                    : "border-silver-200 bg-canvas text-slate-600"
                }`}
              >
                Existing Clinic Patient
              </button>
              <button
                type="button"
                onClick={() => setInviteMode("new_patient")}
                className={`inline-flex items-center gap-1 rounded-lg border px-3 py-1.5 font-medium ${
                  inviteMode === "new_patient"
                    ? "border-sapphire-600 bg-sapphire-50 text-sapphire-800"
                    : "border-silver-200 bg-canvas text-slate-600"
                }`}
              >
                <UserPlus className="h-3.5 w-3.5" />
                Enroll New Adult Patient
              </button>
            </div>

            <div className="flex flex-wrap items-center gap-2.5">
              {inviteMode === "existing" ? (
                <select
                  value={invitePatientId}
                  onChange={(e) => setInvitePatientId(e.target.value)}
                  className="rounded-lg border border-silver-300 bg-white px-3 py-2 text-xs font-semibold text-slate-800"
                >
                  {patientOptions.map((p) => (
                    <option key={p.id} value={p.id}>
                      {p.name}
                    </option>
                  ))}
                </select>
              ) : (
                <>
                  <input
                    type="text"
                    required
                    value={newFullName}
                    onChange={(e) => setNewFullName(e.target.value)}
                    placeholder="Full name (e.g. Jordan Rivera)"
                    className="rounded-lg border border-silver-300 bg-white px-3 py-2 text-xs"
                  />
                  <input
                    type="number"
                    required
                    min={18}
                    max={120}
                    value={newAge}
                    onChange={(e) => setNewAge(e.target.value)}
                    placeholder="Age"
                    className="w-20 rounded-lg border border-silver-300 bg-white px-3 py-2 font-mono text-xs"
                  />
                  <input
                    type="tel"
                    required
                    value={newPhone}
                    onChange={(e) => setNewPhone(e.target.value)}
                    placeholder="+18565550199"
                    className="w-40 rounded-lg border border-silver-300 bg-white px-3 py-2 font-mono text-xs"
                  />
                </>
              )}

              {opsData?.sms_configured && (
                <label className="flex items-center gap-1.5 text-xs text-slate-700">
                  <input
                    type="checkbox"
                    checked={sendSms}
                    onChange={(e) => setSendSms(e.target.checked)}
                  />
                  Queue SMS
                </label>
              )}

              <button
                type="submit"
                disabled={busy}
                className="inline-flex items-center gap-1.5 rounded-lg bg-sapphire-700 px-3.5 py-2 text-xs font-semibold text-white hover:bg-sapphire-800 disabled:opacity-50"
              >
                <Link2 className="h-3.5 w-3.5" />
                {busy ? "Creating..." : "Create 24h Private Invitation"}
              </button>
            </div>
          </form>

          {inviteStatus && (
            <p className="mt-2.5 text-xs font-medium text-slate-700">{inviteStatus}</p>
          )}

          {generatedLink && (
            <div className="mt-3 flex items-center justify-between gap-2 rounded-lg border border-sapphire-200 bg-sapphire-50 px-3 py-2 font-mono text-xs text-sapphire-900">
              <span className="truncate">{generatedLink}</span>
              <button
                type="button"
                onClick={handleCopyInvite}
                className="inline-flex shrink-0 items-center gap-1 rounded bg-white px-2.5 py-1 font-sans text-[11px] font-semibold text-sapphire-700 shadow-sm"
              >
                {copied ? <Check className="h-3 w-3" /> : <Copy className="h-3 w-3" />}
                {copied ? "Copied" : "Copy Link"}
              </button>
            </div>
          )}
        </section>

        {/* 2. Monitoring Readiness List (when connected to live FastAPI) */}
        {opsData && opsData.readiness.length > 0 && (
          <section className="rounded-xl border border-silver-200 bg-surface p-5 shadow-clinical">
            <h2 className="text-sm font-bold text-slate-900">
              Monitoring Readiness ({opsData.readiness_date})
            </h2>
            <div className="mt-3 overflow-x-auto">
              <table className="w-full border-collapse text-left text-xs">
                <thead>
                  <tr className="border-b border-silver-200 bg-canvas text-[11px] font-semibold uppercase text-slate-600">
                    <th className="px-3 py-2">Patient</th>
                    <th className="px-3 py-2">Onboarding State</th>
                    <th className="px-3 py-2">Latest Chart Day</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-silver-200">
                  {opsData.readiness.map((row) => (
                    <tr key={row.patient_id}>
                      <td className="px-3 py-2 font-semibold text-slate-900">{row.patient}</td>
                      <td className="px-3 py-2 font-mono text-sapphire-700">{row.status}</td>
                      <td className="px-3 py-2 font-mono text-slate-600">
                        {row.latest_chart_day ?? "—"}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </section>
        )}

        {/* 3. Device Source Status Matrix */}
        <section className="rounded-xl border border-silver-200 bg-surface p-5 shadow-clinical">
          <h2 className="text-sm font-bold text-slate-900">
            Device Source Status (Measured Day vs. Clinic Receipt vs. Provider Sync)
          </h2>
          <div className="mt-3 overflow-x-auto">
            <table className="w-full border-collapse text-left text-xs">
              <thead>
                <tr className="border-b border-silver-200 bg-canvas text-[11px] font-semibold uppercase text-slate-600">
                  <th className="px-3 py-2.5">Patient</th>
                  <th className="px-3 py-2.5">Source</th>
                  <th className="px-3 py-2.5">Status</th>
                  <th className="px-3 py-2.5">Latest Day</th>
                  <th className="px-3 py-2.5">Provider Synced (UTC)</th>
                  <th className="px-3 py-2.5">Action</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-silver-200 font-mono tabular-nums">
                {opsData && opsData.connections.length > 0
                  ? opsData.connections.map((c) => (
                      <tr key={`${c.patient_id}_${c.provider}`}>
                        <td className="px-3 py-2.5 font-sans font-semibold text-slate-900">
                          {c.patient}
                        </td>
                        <td className="px-3 py-2.5 font-sans text-slate-700">{c.provider}</td>
                        <td className="px-3 py-2.5 font-sans">{c.status}</td>
                        <td className="px-3 py-2.5">{c.latest_day ?? "—"}</td>
                        <td className="px-3 py-2.5">
                          {c.provider_last_synced_at?.replace("T", " ").slice(0, 16) ?? "—"}
                        </td>
                        <td className="px-3 py-2.5 font-sans">
                          <button
                            type="button"
                            onClick={() => handlePreferProvider(c.patient_id, c.provider)}
                            className="rounded border border-silver-200 bg-canvas px-2 py-1 text-[11px] font-medium text-slate-700 hover:bg-silver-100"
                          >
                            {c.preferred_tomorrow ? "Preferred Tomorrow" : "Prefer Tomorrow"}
                          </button>
                        </td>
                      </tr>
                    ))
                  : INITIAL_COHORT_PATIENTS.flatMap((p) =>
                      p.deviceSources.map((src) => (
                        <tr key={`${p.patientId}_${src.provider}`}>
                          <td className="px-3 py-2.5 font-sans font-semibold text-slate-900">
                            {p.fullName}
                          </td>
                          <td className="px-3 py-2.5 font-sans text-slate-700">
                            <span className="inline-flex items-center gap-1.5">
                              <Watch className="h-3.5 w-3.5 text-sapphire-700" />
                              {src.displayName}
                            </span>
                          </td>
                          <td className="px-3 py-2.5 font-sans">
                            {src.status === "connected" ? "Readings received" : "Reading delayed"}
                          </td>
                          <td className="px-3 py-2.5">{src.latestDay ?? "—"}</td>
                          <td className="px-3 py-2.5">
                            {src.providerSyncedAtUtc?.replace("T", " ").slice(0, 16) ?? "—"}
                          </td>
                          <td className="px-3 py-2.5 font-sans text-slate-500">Preview</td>
                        </tr>
                      ))
                    )}
              </tbody>
            </table>
          </div>
        </section>
      </main>
    </div>
  );
}
