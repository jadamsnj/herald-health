"use client";

import React, { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import {
  AlertCircle,
  ArrowLeft,
  Check,
  CheckCircle2,
  Copy,
  Eye,
  History,
  Lock,
  RefreshCw,
  ShieldAlert,
  ShieldCheck,
  Smartphone,
  Stethoscope,
  Watch,
} from "lucide-react";
import {
  ApiRequestError,
  exchangePatientInvitationToken,
  fetchEnabledPatientProviders,
  fetchPatientSession,
  issuePatientMobilePairingCode,
  recordPatientConsent,
  refreshPatientConnections,
  requestPatient21DayHistory,
  revokePatientSharing,
  startPatientCloudDeviceLink,
  submitAuthenticatedPatientCheckIn,
} from "@/lib/api";
import {
  AllowedPatientLifestyle,
  AllowedPatientSymptom,
  PatientPortalSession,
  ProviderChoice,
} from "@/lib/types";

const SYMPTOM_OPTIONS: Array<{ value: AllowedPatientSymptom; label: string }> = [
  { value: "CHILLS", label: "Chills / Feverish" },
  { value: "SORE_THROAT", label: "Sore Throat" },
];

const LIFESTYLE_OPTIONS: Array<{ value: AllowedPatientLifestyle; label: string }> = [
  { value: "ALCOHOL", label: "Alcohol Yesterday" },
  { value: "HARD_WORKOUT", label: "Hard Workout / Race" },
];

const SANDBOX_UI_PREVIEW_SESSION: PatientPortalSession = {
  first_name: "Preview",
  clinic: "South Jersey Sports & Primary Care (UI Preview Only)",
  consent_text:
    "UI SANDBOX PREVIEW — No live patient session cookie is active. Issue a real 24-hour invitation in Connections & Ops (/operations) to test authenticated patient onboarding.",
  consent_version: "preview-only",
  consented: true,
  connections: [],
  source_monitoring_date: "2026-12-01",
  source_monitoring: [],
  checkin_received: false,
  date: "2026-12-01",
  demo: true,
  wearable_api_configured: false,
};

export default function AuthenticatedPatientPortalPage() {
  const [bootState, setBootState] = useState<
    "loading" | "authenticated" | "unauthenticated" | "revoked" | "sandbox_preview"
  >("loading");
  const [session, setSession] = useState<PatientPortalSession | null>(null);
  const [providers, setProviders] = useState<ProviderChoice[]>([]);

  const [bannerError, setBannerError] = useState<string | null>(null);
  const [deviceNotice, setDeviceNotice] = useState<string | null>(null);
  const [revokedDetail, setRevokedDetail] = useState<string | null>(null);
  const [busyAction, setBusyAction] = useState<string | null>(null);

  // Mobile Companion 10-minute pairing code state
  const [pairingCodeFormatted, setPairingCodeFormatted] = useState<string | null>(null);
  const [pairingExpiryLabel, setPairingExpiryLabel] = useState<string | null>(null);
  const [copiedPairing, setCopiedPairing] = useState(false);

  // Scoped Check-In state (matches patient_access.py Checkin schema strictly)
  const [energy, setEnergy] = useState<number>(4);
  const [soreness, setSoreness] = useState<number>(2);
  const [stress, setStress] = useState<number>(2);
  const [symptoms, setSymptoms] = useState<AllowedPatientSymptom[]>([]);
  const [lifestyle, setLifestyle] = useState<AllowedPatientLifestyle[]>([]);
  const [note, setNote] = useState<string>("");
  const [checkInMessage, setCheckInMessage] = useState<string | null>(null);

  const loadAuthenticatedSession = useCallback(async () => {
    const info = await fetchPatientSession();
    setSession(info);
    setBootState("authenticated");

    if (info.consented && info.wearable_api_configured) {
      try {
        const list = await fetchEnabledPatientProviders();
        setProviders(list);
      } catch (err) {
        setProviders([]);
        setDeviceNotice(
          err instanceof Error
            ? err.message
            : "Device choices are temporarily unavailable. Your check-in still works."
        );
      }
    } else {
      setProviders([]);
    }
    return info;
  }, []);

  // Exchange `#token=...` invitation fragment on first load, clear URL bar, and load session
  useEffect(() => {
    let cancelled = false;
    (async () => {
      setBannerError(null);
      try {
        const hashParams = new URLSearchParams(window.location.hash.slice(1));
        const inviteToken = hashParams.get("token");
        const oauthReturnStatus = new URLSearchParams(window.location.search).get("status");

        if (inviteToken || oauthReturnStatus) {
          window.history.replaceState(null, "", window.location.pathname);
        }

        if (inviteToken) {
          await exchangePatientInvitationToken(inviteToken);
        }

        const loaded = await loadAuthenticatedSession();
        if (cancelled) return;

        if (oauthReturnStatus && loaded.consented && loaded.wearable_api_configured) {
          await refreshPatientConnections();
          const refreshed = await loadAuthenticatedSession();
          if (!cancelled && refreshed) {
            setDeviceNotice("Connection status verified with your wearable provider.");
          }
        }
      } catch (err) {
        if (cancelled) return;
        if (err instanceof ApiRequestError && err.status === 401) {
          setBootState("unauthenticated");
          setBannerError(err.message);
        } else {
          setBootState("unauthenticated");
          setBannerError(
            err instanceof Error
              ? err.message
              : "Start your FastAPI server on port 8002 and open a private clinic invitation link."
          );
        }
      }
    })();

    return () => {
      cancelled = true;
    };
  }, [loadAuthenticatedSession]);

  async function handleAcceptConsent(e: React.FormEvent) {
    e.preventDefault();
    if (!session) return;
    setBusyAction("consent");
    setBannerError(null);
    try {
      await recordPatientConsent(session.consent_version);
      await loadAuthenticatedSession();
    } catch (err) {
      setBannerError(err instanceof Error ? err.message : "Could not record authorization.");
    } finally {
      setBusyAction(null);
    }
  }

  async function handleConnectProvider(choice: ProviderChoice) {
    if (bootState === "sandbox_preview") {
      setDeviceNotice("Preview mode: open a real clinic invitation link to connect a wearable.");
      return;
    }
    setBusyAction(`provider:${choice.id}`);
    setDeviceNotice(null);
    setPairingCodeFormatted(null);

    try {
      if (choice.lane === "mobile_hub" || choice.lane === "ble_native") {
        const res = await issuePatientMobilePairingCode(choice.id);
        const grouped = res.code.match(/.{1,4}/g)?.join("-") || res.code;
        setPairingCodeFormatted(grouped);
        setPairingExpiryLabel(
          new Date(res.expires_at).toLocaleTimeString([], {
            hour: "numeric",
            minute: "2-digit",
          })
        );
        setDeviceNotice(`Enter this 10-minute code inside Herald Health Companion (${choice.name}).`);
      } else {
        const res = await startPatientCloudDeviceLink(choice.id);
        window.location.assign(res.authorization_url);
      }
    } catch (err) {
      setDeviceNotice(err instanceof Error ? err.message : "Could not start device connection.");
    } finally {
      setBusyAction(null);
    }
  }

  async function handleRefreshConnections() {
    if (bootState !== "authenticated") return;
    setBusyAction("refresh");
    setDeviceNotice(null);
    try {
      await refreshPatientConnections();
      await loadAuthenticatedSession();
      setDeviceNotice("Connection status checked.");
    } catch (err) {
      setDeviceNotice(err instanceof Error ? err.message : "Could not verify device access.");
    } finally {
      setBusyAction(null);
    }
  }

  async function handleImport21DayHistory() {
    if (bootState !== "authenticated") return;
    setBusyAction("history");
    setDeviceNotice(null);
    try {
      const res = await requestPatient21DayHistory();
      await loadAuthenticatedSession();
      setDeviceNotice(
        res.status === "complete"
          ? `Shared readings from ${res.imported_days} ${res.imported_days === 1 ? "day" : "days"}.`
          : res.status === "pending"
          ? "History request saved. Check back after your wearable syncs or retry shortly."
          : "No eligible readings were available yet."
      );
    } catch (err) {
      setDeviceNotice(err instanceof Error ? err.message : "Could not request 21-day history.");
    } finally {
      setBusyAction(null);
    }
  }

  async function handleSubmitCheckIn(e: React.FormEvent) {
    e.preventDefault();
    if (bootState === "sandbox_preview") {
      setCheckInMessage(
        "UI Sandbox Preview: no patient record was written. Open a private invitation link from /operations to submit an authenticated check-in."
      );
      return;
    }
    setBusyAction("checkin");
    setBannerError(null);
    setCheckInMessage(null);
    try {
      await submitAuthenticatedPatientCheckIn({
        energyRating: energy,
        sorenessRating: soreness,
        stressRating: stress,
        symptoms,
        lifestyleTags: lifestyle,
        freeTextNote: note,
      });
      await loadAuthenticatedSession();
      setCheckInMessage(
        "Your check-in has been saved for your care team. This service is not monitored continuously for emergencies."
      );
    } catch (err) {
      setBannerError(err instanceof Error ? err.message : "Could not save check-in.");
    } finally {
      setBusyAction(null);
    }
  }

  async function handleRevokeSharing() {
    if (bootState !== "authenticated") return;
    const confirmed = window.confirm(
      "Stop future sharing with this clinic and sign out of this patient session?"
    );
    if (!confirmed) return;

    setBusyAction("revoke");
    try {
      const res = await revokePatientSharing();
      setSession(null);
      setPairingCodeFormatted(null);
      setRevokedDetail(res.detail);
      setBootState("revoked");
    } catch (err) {
      setBannerError(err instanceof Error ? err.message : "Could not revoke sharing.");
    } finally {
      setBusyAction(null);
    }
  }

  async function handleCopyPairingCode() {
    if (!pairingCodeFormatted) return;
    await navigator.clipboard.writeText(pairingCodeFormatted);
    setCopiedPairing(true);
    setTimeout(() => setCopiedPairing(false), 1800);
  }

  function toggleTyped<T extends string>(list: T[], val: T, setter: (next: T[]) => void) {
    setter(list.includes(val) ? list.filter((x) => x !== val) : [...list, val]);
  }

  return (
    <div className="min-h-screen bg-canvas px-4 py-6">
      <div className="mx-auto max-w-lg space-y-4">
        {/* Top Navigation & Session Security Badge */}
        <div className="flex items-center justify-between">
          <Link
            href="/operations"
            className="inline-flex items-center gap-1.5 text-xs font-medium text-slate-600 hover:text-sapphire-700"
          >
            <ArrowLeft className="h-3.5 w-3.5" />
            Clinic Invitations (/operations)
          </Link>

          <span
            className={`inline-flex items-center gap-1 rounded-full border px-2.5 py-0.5 text-[11px] font-semibold ${
              bootState === "authenticated"
                ? "border-emerald-200 bg-emerald-50 text-emerald-800"
                : bootState === "sandbox_preview"
                ? "border-amber-200 bg-amber-50 text-amber-800"
                : "border-silver-200 bg-surface text-slate-600"
            }`}
          >
            <Lock className="h-3 w-3" />
            {bootState === "authenticated"
              ? "HttpOnly Session Verified"
              : bootState === "sandbox_preview"
              ? "UI Sandbox Preview (Unauthenticated)"
              : "Invitation Required"}
          </span>
        </div>

        {/* Loading State */}
        {bootState === "loading" && (
          <section className="rounded-2xl border border-silver-200 bg-surface p-6 text-center shadow-clinical">
            <p className="text-sm font-medium text-slate-700">
              Verifying your private clinic session...
            </p>
          </section>
        )}

        {/* Revoked Confirmation State */}
        {bootState === "revoked" && (
          <section className="rounded-2xl border border-silver-200 bg-surface p-6 shadow-clinical">
            <div className="flex items-center gap-2 text-sm font-bold text-slate-900">
              <ShieldAlert className="h-4 w-4 text-rose-600" />
              Future Sharing Stopped
            </div>
            <p className="mt-2 text-xs leading-relaxed text-slate-600">{revokedDetail}</p>
          </section>
        )}

        {/* Unauthenticated Gate (No Fake Local Patient ID!) */}
        {bootState === "unauthenticated" && (
          <section className="rounded-2xl border border-silver-200 bg-surface p-6 shadow-clinical">
            <div className="flex items-center gap-2 text-xs font-semibold text-sapphire-700">
              <Stethoscope className="h-4 w-4" />
              <span>Herald Health Prescribed Patient Portal</span>
            </div>
            <h1 className="mt-2 font-serif text-3xl text-slate-900">
              Open Your Private Clinic Invitation
            </h1>
            <p className="mt-2 text-xs leading-relaxed text-slate-600">
              Patient check-ins and wearable connections use a private, single-use clinic
              invitation link (<code className="font-mono">/connect#token=...</code>) backed by an
              encrypted 7-day <code className="font-mono">HttpOnly</code> session cookie. Patient
              IDs are never accepted from browser form inputs.
            </p>

            {bannerError && (
              <div className="mt-3 flex items-start gap-2 rounded-xl border border-amber-200 bg-amber-50 p-3 text-xs text-amber-900">
                <AlertCircle className="mt-0.5 h-4 w-4 shrink-0 text-amber-700" />
                <span>{bannerError}</span>
              </div>
            )}

            <div className="mt-4 flex flex-col gap-2 sm:flex-row">
              <Link
                href="/operations"
                className="inline-flex flex-1 items-center justify-center gap-1.5 rounded-xl bg-sapphire-700 px-4 py-2.5 text-xs font-semibold text-white shadow-sm hover:bg-sapphire-800"
              >
                Create Test Invitation in /operations
              </Link>
              <button
                type="button"
                onClick={() => {
                  setSession(SANDBOX_UI_PREVIEW_SESSION);
                  setBootState("sandbox_preview");
                }}
                className="inline-flex items-center justify-center gap-1.5 rounded-xl border border-silver-300 bg-canvas px-3.5 py-2.5 text-xs font-medium text-slate-700 hover:bg-silver-100"
              >
                <Eye className="h-3.5 w-3.5" />
                Inspect UI Layout Only
              </button>
            </div>
          </section>
        )}

        {/* Active Authenticated Session (or Explicitly-Badged UI Sandbox Preview) */}
        {(bootState === "authenticated" || bootState === "sandbox_preview") && session && (
          <>
            {/* Header + Clinic Consent Gate */}
            <section className="rounded-2xl border border-silver-200 bg-surface p-5 shadow-clinical">
              <div className="flex items-center justify-between gap-2">
                <div className="flex items-center gap-2 text-xs font-semibold text-sapphire-700">
                  <Stethoscope className="h-4 w-4" />
                  <span>{session.clinic}</span>
                </div>
                {session.demo && (
                  <span className="rounded border border-silver-200 bg-canvas px-2 py-0.5 font-mono text-[10px] text-slate-600">
                    Synthetic Demo
                  </span>
                )}
              </div>

              <h1 className="mt-1.5 font-serif text-3xl text-slate-900">
                Hello, {session.first_name}.
              </h1>
              <p className="mt-1 text-xs leading-relaxed text-slate-600">
                Your care team reviews daily recovery trends and check-ins during morning rounds.
                This service is not monitored continuously and is not for medical emergencies—call
                911 for urgent symptoms.
              </p>

              {bannerError && (
                <div className="mt-3 rounded-xl border border-rose-200 bg-rose-50 p-3 text-xs font-medium text-rose-800">
                  {bannerError}
                </div>
              )}

              {/* Server-Backed Authorization Form when session.consented === false */}
              {!session.consented ? (
                <form onSubmit={handleAcceptConsent} className="mt-4 space-y-3">
                  <div className="rounded-xl border border-silver-200 bg-canvas p-3.5 text-xs leading-relaxed text-slate-700">
                    <div className="mb-1 font-semibold text-slate-900">
                      Patient Sharing Authorization
                    </div>
                    <p>{session.consent_text}</p>
                    <div className="mt-2 font-mono text-[10px] text-slate-400">
                      Version hash: {session.consent_version.slice(0, 16)}
                    </div>
                  </div>
                  <button
                    type="submit"
                    disabled={busyAction === "consent"}
                    className="w-full rounded-xl bg-sapphire-700 py-2.5 text-xs font-semibold text-white shadow-sm transition hover:bg-sapphire-800 disabled:opacity-50"
                  >
                    {busyAction === "consent"
                      ? "Recording Authorization..."
                      : "I Agree & Authorize Clinic Sharing"}
                  </button>
                </form>
              ) : (
                <div className="mt-3 flex items-center justify-between rounded-xl border border-emerald-200 bg-emerald-50/70 px-3 py-2 text-xs text-emerald-900">
                  <span className="inline-flex items-center gap-1.5 font-medium">
                    <ShieldCheck className="h-4 w-4 text-emerald-600" />
                    Clinic sharing authorization recorded
                  </span>
                  <span className="font-mono text-[11px]">{session.date}</span>
                </div>
              )}
            </section>

            {/* Unlocked Only After Server-Recorded Consent */}
            {session.consented && (
              <>
                {/* 1. Scoped Daily Check-In (POST /api/v1/patient/check-in) */}
                <section className="rounded-2xl border border-silver-200 bg-surface p-5 shadow-clinical">
                  <div className="flex items-center justify-between">
                    <h2 className="text-sm font-bold text-slate-900">
                      1. Daily Morning Check-In
                    </h2>
                    <span className="font-mono text-[11px] text-slate-500">{session.date}</span>
                  </div>

                  {session.checkin_received && !checkInMessage && (
                    <div className="mt-3 flex items-center gap-2 rounded-xl border border-emerald-200 bg-emerald-50 px-3 py-2 text-xs font-medium text-emerald-900">
                      <CheckCircle2 className="h-4 w-4 text-emerald-600" />
                      Today&apos;s check-in is on file. Submitting again updates today&apos;s entry.
                    </div>
                  )}

                  {checkInMessage && (
                    <div className="mt-3 rounded-xl border border-sapphire-200 bg-sapphire-50 p-3 text-xs font-medium text-sapphire-900">
                      {checkInMessage}
                    </div>
                  )}

                  <form onSubmit={handleSubmitCheckIn} className="mt-4 space-y-4 text-xs">
                    {(
                      [
                        {
                          label: "Energy",
                          val: energy,
                          set: setEnergy,
                          low: "Very low",
                          high: "Very high",
                        },
                        {
                          label: "Soreness",
                          val: soreness,
                          set: setSoreness,
                          low: "None",
                          high: "Severe",
                        },
                        {
                          label: "Stress",
                          val: stress,
                          set: setStress,
                          low: "Very low",
                          high: "Very high",
                        },
                      ] as const
                    ).map((row) => (
                      <div key={row.label}>
                        <div className="flex justify-between text-xs font-medium text-slate-700">
                          <span>{row.label}</span>
                          <span className="font-mono text-[11px] text-slate-500">
                            1 ({row.low}) – 5 ({row.high})
                          </span>
                        </div>
                        <div className="mt-1.5 grid grid-cols-5 gap-1.5">
                          {[1, 2, 3, 4, 5].map((n) => (
                            <button
                              key={n}
                              type="button"
                              onClick={() => row.set(n)}
                              className={`rounded-xl border py-2 font-mono text-sm font-bold transition ${
                                row.val === n
                                  ? "border-sapphire-700 bg-sapphire-700 text-white shadow-sm"
                                  : "border-silver-200 bg-canvas text-slate-700 hover:bg-silver-100"
                              }`}
                            >
                              {n}
                            </button>
                          ))}
                        </div>
                      </div>
                    ))}

                    <div>
                      <span className="block font-medium text-slate-700">Symptoms today</span>
                      <div className="mt-1.5 flex flex-wrap gap-1.5">
                        {SYMPTOM_OPTIONS.map((s) => (
                          <button
                            key={s.value}
                            type="button"
                            onClick={() => toggleTyped(symptoms, s.value, setSymptoms)}
                            className={`rounded-full border px-3 py-1 text-xs font-medium transition ${
                              symptoms.includes(s.value)
                                ? "border-rose-600 bg-rose-600 text-white"
                                : "border-silver-200 bg-canvas text-slate-700"
                            }`}
                          >
                            {s.label}
                          </button>
                        ))}
                      </div>
                    </div>

                    <div>
                      <span className="block font-medium text-slate-700">
                        Context from yesterday
                      </span>
                      <div className="mt-1.5 flex flex-wrap gap-1.5">
                        {LIFESTYLE_OPTIONS.map((c) => (
                          <button
                            key={c.value}
                            type="button"
                            onClick={() => toggleTyped(lifestyle, c.value, setLifestyle)}
                            className={`rounded-full border px-3 py-1 text-xs font-medium transition ${
                              lifestyle.includes(c.value)
                                ? "border-sapphire-700 bg-sapphire-700 text-white"
                                : "border-silver-200 bg-canvas text-slate-700"
                            }`}
                          >
                            {c.label}
                          </button>
                        ))}
                      </div>
                    </div>

                    <input
                      type="text"
                      maxLength={500}
                      value={note}
                      onChange={(e) => setNote(e.target.value)}
                      placeholder="Optional note for your care team..."
                      className="w-full rounded-xl border border-silver-300 bg-white px-3 py-2 text-xs text-slate-800 focus:border-sapphire-600 focus:outline-none"
                    />

                    <button
                      type="submit"
                      disabled={busyAction === "checkin"}
                      className="w-full rounded-xl bg-sapphire-700 py-2.5 text-sm font-semibold text-white shadow-sm transition hover:bg-sapphire-800 disabled:opacity-50"
                    >
                      {busyAction === "checkin" ? "Saving Check-In..." : "Submit Daily Check-In"}
                    </button>
                  </form>
                </section>

                {/* 2. Live Wearable Connections, Pairing Codes & Provenance */}
                <section className="rounded-2xl border border-silver-200 bg-surface p-5 shadow-clinical">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <h2 className="text-sm font-bold text-slate-900">
                      2. Wearable &amp; Home Device Sharing
                    </h2>
                    {session.wearable_api_configured && (
                      <button
                        type="button"
                        disabled={busyAction === "refresh"}
                        onClick={handleRefreshConnections}
                        className="inline-flex items-center gap-1 rounded-lg border border-silver-200 bg-canvas px-2.5 py-1 text-[11px] font-semibold text-slate-700 hover:bg-silver-100"
                      >
                        <RefreshCw className="h-3 w-3 text-sapphire-700" />
                        Check Status
                      </button>
                    )}
                  </div>

                  {deviceNotice && (
                    <div className="mt-3 rounded-xl border border-sapphire-200 bg-sapphire-50 p-3 text-xs text-sapphire-900">
                      {deviceNotice}
                    </div>
                  )}

                  {/* 10-Minute Single-Use Companion Pairing Code Box */}
                  {pairingCodeFormatted && (
                    <div className="mt-3 rounded-xl border border-sapphire-300 bg-sapphire-50/80 p-3.5 text-xs">
                      <div className="font-semibold text-sapphire-950">
                        Herald Health Companion Pairing Code
                      </div>
                      <div className="mt-2 flex items-center justify-between gap-2 rounded-lg border border-sapphire-200 bg-white px-3 py-2">
                        <span className="font-mono text-sm font-bold tracking-wider text-slate-900">
                          {pairingCodeFormatted}
                        </span>
                        <button
                          type="button"
                          onClick={handleCopyPairingCode}
                          className="inline-flex items-center gap-1 rounded bg-sapphire-700 px-2.5 py-1 text-[11px] font-semibold text-white"
                        >
                          {copiedPairing ? (
                            <Check className="h-3 w-3" />
                          ) : (
                            <Copy className="h-3 w-3" />
                          )}
                          {copiedPairing ? "Copied" : "Copy"}
                        </button>
                      </div>
                      {pairingExpiryLabel && (
                        <p className="mt-1.5 text-[11px] text-sapphire-800">
                          Single-use code expires at {pairingExpiryLabel}.
                        </p>
                      )}
                    </div>
                  )}

                  {/* Existing Verified Device Connections */}
                  {session.connections.length > 0 && (
                    <div className="mt-3 space-y-2">
                      {session.connections.map((conn) => (
                        <div
                          key={conn.provider}
                          className="rounded-xl border border-silver-200 bg-canvas p-3 text-xs"
                        >
                          <div className="flex items-center justify-between font-semibold text-slate-900">
                            <span className="capitalize">{conn.provider.replace("_", " ")}</span>
                            <span className="rounded-full bg-white px-2.5 py-0.5 text-[11px] text-sapphire-700 ring-1 ring-silver-200">
                              {conn.status}
                            </span>
                          </div>
                          <div className="mt-1.5 flex flex-wrap gap-3 font-mono text-[11px] text-slate-500">
                            <span>Latest day: {conn.latest_day ?? "none yet"}</span>
                            {conn.provider_last_synced_at && (
                              <span>
                                Provider sync: {conn.provider_last_synced_at.slice(11, 16)} UTC
                              </span>
                            )}
                          </div>
                        </div>
                      ))}

                      {session.connections.some((c) => c.can_import) && (
                        <button
                          type="button"
                          disabled={busyAction === "history"}
                          onClick={handleImport21DayHistory}
                          className="inline-flex w-full items-center justify-center gap-1.5 rounded-xl border border-sapphire-300 bg-sapphire-50 py-2 text-xs font-semibold text-sapphire-800 hover:bg-sapphire-100"
                        >
                          <History className="h-3.5 w-3.5" />
                          {busyAction === "history"
                            ? "Requesting 21-Day History..."
                            : "Share the Last 21 Days"}
                        </button>
                      )}
                    </div>
                  )}

                  {/* Enabled Provider Choices from GET /api/v1/patient/providers */}
                  <div className="mt-3 space-y-2">
                    {!session.wearable_api_configured ? (
                      <p className="rounded-xl border border-silver-200 bg-canvas p-3 text-xs text-slate-600">
                        Your clinic has not connected its live wearable service yet. Your daily
                        check-in above is active and goes straight to your care team.
                      </p>
                    ) : providers.length === 0 ? (
                      <p className="rounded-xl border border-silver-200 bg-canvas p-3 text-xs text-slate-600">
                        Your clinic has not enabled any cloud or mobile device providers yet.
                      </p>
                    ) : (
                      providers.map((choice) => {
                        const Icon = choice.lane === "mobile_hub" ? Smartphone : Watch;
                        return (
                          <button
                            key={choice.id}
                            type="button"
                            disabled={busyAction === `provider:${choice.id}`}
                            onClick={() => handleConnectProvider(choice)}
                            className="flex w-full items-center justify-between rounded-xl border border-silver-200 bg-canvas p-3 text-left transition hover:border-sapphire-400 hover:bg-sapphire-50/40"
                          >
                            <div className="flex items-center gap-2.5">
                              <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-white text-sapphire-700 shadow-sm">
                                <Icon className="h-4 w-4" />
                              </div>
                              <div>
                                <div className="text-xs font-semibold text-slate-900">
                                  Connect {choice.name}
                                </div>
                                <div className="text-[11px] text-slate-500">
                                  {choice.lane === "mobile_hub"
                                    ? "10-minute pairing code for Herald Health Companion"
                                    : "Direct provider OAuth sign-in"}
                                </div>
                              </div>
                            </div>
                            <span className="rounded-full bg-sapphire-700 px-2.5 py-1 text-[10px] font-semibold text-white">
                              Connect
                            </span>
                          </button>
                        );
                      })
                    )}
                  </div>
                </section>

                {/* 3. Revoke Sharing Footer */}
                {bootState === "authenticated" && (
                  <div className="pt-1 text-center">
                    <button
                      type="button"
                      disabled={busyAction === "revoke"}
                      onClick={handleRevokeSharing}
                      className="text-xs font-medium text-rose-700 underline hover:text-rose-800"
                    >
                      Stop future sharing with {session.clinic}
                    </button>
                  </div>
                )}
              </>
            )}
          </>
        )}
      </div>
    </div>
  );
}
