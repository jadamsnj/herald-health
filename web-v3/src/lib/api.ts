import { INITIAL_COHORT_PATIENTS } from "./mockCohortData";
import {
  AllowedPatientLifestyle,
  AllowedPatientSymptom,
  MonitoringPlan,
  OperationsSummaryResponse,
  PatientConnectionRow,
  PatientPortalSession,
  PatientRecord,
  ProviderChoice,
  SpotMeasurement,
  SummaryStyle,
} from "./types";

const DEFAULT_CLINIC = process.env.NEXT_PUBLIC_DEFAULT_CLINIC_ID || "clinic_sj_sports_med";

export interface BackendConnectionState {
  connected: boolean;
  origin: string;
  modeLabel: string;
  clinicianId: string;
  clinicianName: string;
  clinicId: string;
  clinicName: string;
}

export class ApiRequestError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.name = "ApiRequestError";
    this.status = status;
  }
}

async function sameOriginJson<T>(path: string, body?: unknown, method?: string): Promise<T> {
  const httpMethod = method || (body !== undefined ? "POST" : "GET");
  const res = await fetch(path, {
    method: httpMethod,
    credentials: "same-origin",
    headers: body !== undefined ? { "Content-Type": "application/json" } : {},
    body: body !== undefined ? JSON.stringify(body) : undefined,
  });

  const payload = await res.json().catch(() => null);
  if (!res.ok || payload === null) {
    const detail =
      typeof payload?.detail === "string"
        ? payload.detail
        : res.status >= 500 || payload === null
        ? "Herald Health is temporarily unavailable. Please try again."
        : `Request failed (HTTP ${res.status}).`;
    throw new ApiRequestError(res.status, detail);
  }
  return payload as T;
}

// ============================================================================
// 1. AUTHENTICATED PATIENT PORTAL API (HttpOnly cookie `winslow_patient`)
// ============================================================================

export async function exchangePatientInvitationToken(token: string): Promise<{ status: string }> {
  return sameOriginJson("/api/v1/onboarding/exchange", { token });
}

export async function fetchPatientSession(): Promise<PatientPortalSession> {
  return sameOriginJson("/api/v1/patient/session");
}

export async function recordPatientConsent(version: string): Promise<{ status: string }> {
  return sameOriginJson("/api/v1/patient/consent", {
    accepted: true,
    version,
  });
}

export async function fetchEnabledPatientProviders(): Promise<ProviderChoice[]> {
  return sameOriginJson("/api/v1/patient/providers");
}

export async function startPatientCloudDeviceLink(
  provider: string
): Promise<{ authorization_url: string }> {
  return sameOriginJson("/api/v1/patient/device-link", { provider });
}

export async function issuePatientMobilePairingCode(
  provider: string
): Promise<{ code: string; expires_at: string }> {
  return sameOriginJson("/api/v1/patient/mobile-pairing", { provider });
}

export async function refreshPatientConnections(): Promise<PatientConnectionRow[]> {
  return sameOriginJson("/api/v1/patient/refresh-connections", {});
}

export async function requestPatient21DayHistory(): Promise<{
  status: "complete" | "pending" | string;
  imported_days: number;
  through_day: string;
}> {
  return sameOriginJson("/api/v1/patient/import-history", {});
}

export async function submitAuthenticatedPatientCheckIn(payload: {
  energyRating: number;
  sorenessRating: number;
  stressRating: number;
  symptoms: AllowedPatientSymptom[];
  lifestyleTags: AllowedPatientLifestyle[];
  freeTextNote: string | null;
}): Promise<{ status: string; date: string }> {
  return sameOriginJson("/api/v1/patient/check-in", {
    energy_rating: payload.energyRating,
    soreness_rating: payload.sorenessRating,
    stress_rating: payload.stressRating,
    symptoms: payload.symptoms,
    lifestyle_tags: payload.lifestyleTags,
    free_text_note: payload.freeTextNote?.trim() ? payload.freeTextNote.trim() : null,
  });
}

export async function revokePatientSharing(): Promise<{ status: string; detail: string }> {
  return sameOriginJson("/api/v1/patient/revoke", {});
}

// ============================================================================
// 2. CLINICIAN OPERATIONS & ONBOARDING INVITATIONS
// ============================================================================

export async function fetchOperationsWorkspace(): Promise<OperationsSummaryResponse> {
  return sameOriginJson("/api/v1/operations");
}

export async function createPatientInvitation(
  payload:
    | { patient_id: string; send_sms: boolean }
    | { full_name: string; age: number; phone_e164: string; send_sms: boolean }
): Promise<{
  patient_id: string;
  invite_url: string;
  expires_at: string;
  delivery: string;
}> {
  return sameOriginJson("/api/v1/onboarding/invite", payload);
}

export async function setPreferredTomorrowProvider(
  patientId: string,
  provider: string
): Promise<{ patient_id: string; provider: string; effective: string }> {
  return sameOriginJson("/api/v1/operations/preferred-provider", {
    patient_id: patientId,
    provider,
  });
}

// ============================================================================
// 3. CLINICIAN COMMAND CENTER, ROUNDS, OUTREACH & MONITORING PLANS
// ============================================================================

export async function loadClinicWorkspace(
  reportDate: string,
  fallbackClinicId: string = DEFAULT_CLINIC
): Promise<{ patients: PatientRecord[]; backend: BackendConnectionState }> {
  try {
    const controller = new AbortController();
    const timeout = setTimeout(() => controller.abort(), 2200);

    const wsRes = await fetch("/api/v1/workspace", {
      signal: controller.signal,
      credentials: "same-origin",
    });
    clearTimeout(timeout);

    if (wsRes.status === 401) {
      window.location.assign("/auth/login");
      throw new Error("Redirecting to Cognito sign-in");
    }
    if (!wsRes.ok) {
      throw new Error(`HTTP ${wsRes.status}`);
    }

    const ws = await wsRes.json();
    const activeClinicId: string = ws.clinic_id || fallbackClinicId;

    const digest = await sameOriginJson<{
      prioritized_call_queue: Array<{
        patient?: { patient_id?: string; full_name?: string; age?: number; phone_e164?: string; assigned_clinician_id?: string; tags?: string[] };
        triage?: {
          priority_score?: number;
          tier?: PatientRecord["tier"];
          consecutive_strain_days?: number;
          headline_summary?: string;
          triggered_reasons?: string[];
        };
        call_workflow?: { call_status?: PatientRecord["callStatus"] };
      }>;
    }>(
      `/api/v1/doctor/morning-digest?clinic_id=${encodeURIComponent(
        activeClinicId
      )}&target_date=${encodeURIComponent(reportDate)}&include_watch_list=true`
    );

    const byId = new Map<string, PatientRecord>(
      INITIAL_COHORT_PATIENTS.map((p) => [p.patientId, structuredClone(p)])
    );

    for (const item of digest.prioritized_call_queue || []) {
      const pid = item.patient?.patient_id;
      if (!pid) continue;
      const existing = byId.get(pid);
      if (existing) {
        existing.priorityScore = item.triage?.priority_score ?? existing.priorityScore;
        existing.tier = item.triage?.tier ?? existing.tier;
        existing.streakDays = item.triage?.consecutive_strain_days ?? existing.streakDays;
        existing.headlineSummary = item.triage?.headline_summary ?? existing.headlineSummary;
        existing.triggeredReasons = item.triage?.triggered_reasons ?? existing.triggeredReasons;
        existing.callStatus = item.call_workflow?.call_status ?? existing.callStatus;
      }
    }

    return {
      patients: Array.from(byId.values()),
      backend: {
        connected: true,
        origin: "/api/v1 (FastAPI Proxy)",
        modeLabel: "FastAPI Connected",
        clinicianId: ws.clinician_id || "dr_patel_01",
        clinicianName: ws.clinician_name || "Dr. Arjun Patel, MD",
        clinicId: activeClinicId,
        clinicName: ws.clinic_name || "South Jersey Sports Medicine",
      },
    };
  } catch {
    return {
      patients: structuredClone(INITIAL_COHORT_PATIENTS),
      backend: {
        connected: false,
        origin: "Offline Preview",
        modeLabel: "Offline Seeded Preview",
        clinicianId: "dr_patel_01",
        clinicianName: "Dr. Arjun Patel, MD",
        clinicId: fallbackClinicId,
        clinicName: "South Jersey Sports & Primary Care",
      },
    };
  }
}

export async function postCallLog(payload: {
  patientId: string;
  clinicianId: string;
  summaryDate: string;
  durationSeconds: number;
  clinicalNotes: string;
}): Promise<boolean> {
  try {
    await sameOriginJson("/api/v1/calls/log", {
      patient_id: payload.patientId,
      clinician_id: payload.clinicianId,
      summary_date: payload.summaryDate,
      duration_seconds: payload.durationSeconds,
      clinical_notes: payload.clinicalNotes,
    });
    return true;
  } catch {
    return false;
  }
}

export async function postOutreachAttempt(payload: {
  attemptId: string;
  patientId: string;
  clinicId: string;
  clinicianId: string;
  summaryDate: string;
  outcome: "NO_ANSWER" | "VOICEMAIL";
  nextStep: string;
}): Promise<boolean> {
  try {
    await sameOriginJson("/api/v1/outreach/attempts", {
      attempt_id: payload.attemptId,
      patient_id: payload.patientId,
      clinic_id: payload.clinicId,
      clinician_id: payload.clinicianId,
      summary_date: payload.summaryDate,
      outcome: payload.outcome,
      next_step: payload.nextStep,
    });
    return true;
  } catch {
    return false;
  }
}

export async function saveBackendMonitoringPlan(
  patientId: string,
  payload: {
    expectedRevision: number;
    effectiveDate: string;
    cadence: MonitoringPlan["cadence"];
    metrics: MonitoringPlan["metrics"];
    coverForOwner?: boolean;
    reassignOwnerToMe?: boolean;
  }
): Promise<{ ok: boolean; error?: string }> {
  try {
    const body: Record<string, unknown> = {
      expected_revision: payload.expectedRevision,
      effective_date: payload.effectiveDate,
      cadence: payload.cadence,
      metrics: payload.metrics,
    };
    if (payload.coverForOwner) {
      body.cover_for_owner = true;
    }
    if (payload.reassignOwnerToMe) {
      body.reassign_owner_to_me = true;
    }
    await sameOriginJson(
      `/api/v1/doctor/patients/${encodeURIComponent(patientId)}/monitoring-plan`,
      body
    );
    return { ok: true };
  } catch (err) {
    return { ok: false, error: err instanceof Error ? err.message : "Could not save plan" };
  }
}

export async function postSpotMeasurement(
  patientId: string,
  obs: Omit<SpotMeasurement, "id" | "receivedAt" | "deviceKey" | "origin"> & { eventId: string }
): Promise<boolean> {
  try {
    await sameOriginJson(
      `/api/v1/doctor/patients/${encodeURIComponent(patientId)}/spot-observations`,
      {
        event_id: obs.eventId,
        kind: obs.kind,
        measured_at: obs.measuredAt,
        unit: obs.unit,
        quality: obs.quality,
        systolic: obs.systolic ?? null,
        diastolic: obs.diastolic ?? null,
        weight: obs.weight ?? null,
        source: {
          provider: obs.provider,
          device_model: obs.deviceModel,
        },
      }
    );
    return true;
  } catch {
    return false;
  }
}

export async function requestBedrockSummary(
  patientId: string,
  reportDate: string,
  style: SummaryStyle,
  clinicId: string = DEFAULT_CLINIC
): Promise<string | null> {
  try {
    const data = await sameOriginJson<{ summary_markdown?: string }>(
      `/api/v1/agent/summarize-patient/${encodeURIComponent(
        patientId
      )}?clinic_id=${encodeURIComponent(clinicId)}&target_date=${encodeURIComponent(
        reportDate
      )}&style_override=${style}`,
      {}
    );
    return data.summary_markdown || null;
  } catch {
    return null;
  }
}
