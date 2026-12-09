export type TriageTier =
  | "ACTION_REQUIRED"
  | "WATCH_LIST"
  | "STABLE"
  | "INSUFFICIENT_DATA"
  | "MISSING_SYNC"
  | "UNSCORED";

export type FhirAppointmentStatus =
  | "arrived"
  | "checked-in"
  | "booked"
  | "fulfilled"
  | "cancelled";

export type LayoutVariant = "trends_first" | "brief_first";
export type SummaryStyle = "soap" | "bullets";

export type PlanMetricKey =
  | "resting_hr"
  | "hrv"
  | "respiratory_rate"
  | "oxygen_saturation"
  | "sleep"
  | "steps";

export interface DailyPoint {
  date: string;
  rhr: number | null;
  hrv: number | null;
  resp: number | null;
  spo2: number | null;
  tempDelta: number | null;
  sleepMins: number | null;
  wearHours: number | null;
  symptoms: string[];
  lifestyle: string[];
  spotBpSys?: number;
  spotBpDia?: number;
  spotBpQuality?: string;
  spotWeight?: number;
  spotWeightUnit?: "lb" | "kg";
}

export interface SpotMeasurement {
  id: string;
  kind: "blood_pressure" | "weight";
  measuredAt: string;
  receivedAt: string;
  systolic?: number;
  diastolic?: number;
  weight?: number;
  unit: "mmHg" | "lb" | "kg";
  quality: string | null;
  provider: string;
  deviceModel: string;
  deviceKey: string;
  origin: "direct" | "open_wearables" | "companion";
}

export interface OutreachAttemptItem {
  id: string;
  attemptedAtUtc: string;
  clinicianName: string;
  outcome: "REACHED_PATIENT" | "NO_ANSWER" | "VOICEMAIL";
  durationSeconds?: number;
  nextStep: string;
}

export interface MonitoringPlan {
  revision: number;
  ownerId: string;
  ownerName: string;
  authorId?: string;
  authorName?: string;
  cadence: "daily" | "weekly" | "monthly";
  metrics: PlanMetricKey[];
  effectiveDate: string;
}

export interface DeviceSourceStatus {
  provider: string;
  displayName: string;
  lane: "ble_native" | "cloud_oauth" | "mobile_hub";
  status: "connected" | "waiting_first_reading" | "reading_delayed" | "reconnect_needed";
  latestDay: string | null;
  receivedAtUtc: string | null;
  providerSyncedAtUtc: string | null;
  checkedAtUtc: string;
  wearTimeVerified: boolean;
}

export interface ScheduledAppointment {
  appointmentId: string;
  scheduledTimeLabel: string;
  scheduledStartIso: string;
  durationMins: number;
  visitType: string;
  fhirStatus: FhirAppointmentStatus;
  room: string;
  clinicianId: string;
  clinicianName: string;
  reasonForVisit: string;
}

export interface RpmBillingTracker {
  fdaClearedDevice: boolean;
  transmittedDays30d: number;
  deviceSupplyCode: "CPT_99454" | "CPT_99445" | null;
  interactiveMinutesMonth: number;
  careMgmtCode: "CPT_99457" | "CPT_99470" | null;
  minutesNeededFor99457: number;
}

export interface PatientRecord {
  patientId: string;
  fullName: string;
  age: number;
  phoneE164: string;
  assignedClinicianId: string;
  assignedClinicianName: string;
  tags: string[];
  primaryProvider: string;
  primaryDeviceLabel: string;
  tier: TriageTier;
  priorityScore: number;
  streakDays: number;
  callStatus: "PENDING_OUTREACH" | "COMPLETED" | "NONE";
  headlineSummary: string;
  triggeredReasons: string[];
  baselines: {
    rhrMean: number;
    rhrStd: number;
    hrvMean: number;
    hrvStd: number;
    respMean: number;
    respStd: number;
    spo2Mean: number;
  };
  todayMetrics: {
    rhr: number | null;
    hrv: number | null;
    resp: number | null;
    spo2: number | null;
    tempDelta: number | null;
    sleepMins: number | null;
    wearHours: number | null;
  };
  todayCheckIn: {
    received: boolean;
    loggedAtLabel: string | null;
    energy: number | null;
    soreness: number | null;
    stress: number | null;
    symptoms: string[];
    lifestyle: string[];
    note: string | null;
  };
  soapSummary: {
    subjective: string;
    objective: string;
    clinicalPrompts: string[];
  };
  executiveBullets: string[];
  series21d: DailyPoint[];
  spotMeasurements: SpotMeasurement[];
  outreachHistory: OutreachAttemptItem[];
  monitoringPlan: MonitoringPlan;
  deviceSources: DeviceSourceStatus[];
  rpmTracker: RpmBillingTracker;
  appointment?: ScheduledAppointment;
}

// ---------- Authenticated Patient Session & Operations Contracts ----------

export type AllowedPatientSymptom = "CHILLS" | "SORE_THROAT";
export type AllowedPatientLifestyle = "ALCOHOL" | "HARD_WORKOUT";

export interface PatientConnectionRow {
  patient_id: string;
  patient: string;
  provider: string;
  status: string;
  can_import: boolean;
  preferred_tomorrow?: boolean;
  latest_day: string | null;
  checked_at: string | null;
  connection_status: string;
  provider_last_synced_at: string | null;
}

export interface SourceMonitoringRow {
  patient_id: string;
  patient?: string;
  provider: string;
  device_key?: string | null;
  latest_day: string | null;
  received_at: string | null;
  provider_last_synced_at: string | null;
  checked_at: string | null;
  freshness: string;
  wear_time_hours: number | null;
}

export interface PatientPortalSession {
  first_name: string;
  clinic: string;
  consent_text: string;
  consent_version: string;
  consented: boolean;
  connections: PatientConnectionRow[];
  source_monitoring_date: string;
  source_monitoring: SourceMonitoringRow[];
  checkin_received: boolean;
  date: string;
  demo: boolean;
  wearable_api_configured: boolean;
}

export interface ProviderChoice {
  id: string;
  name: string;
  lane: "cloud_oauth" | "mobile_hub" | "ble_native";
}

export interface OperationsSummaryResponse {
  auth_mode: string;
  wearable_api_configured: boolean;
  enrolled_patients: number;
  scheduler_enabled: boolean;
  delivery_enabled: boolean;
  sms_configured: boolean;
  timezone: string;
  schedule: string[];
  outbox: Record<string, number>;
  patients: Array<{ id: string; name: string }>;
  connections: PatientConnectionRow[];
  source_monitoring_date: string;
  source_monitoring: SourceMonitoringRow[];
  readiness_date: string;
  readiness: Array<{
    patient_id: string;
    patient: string;
    status: string;
    latest_chart_day: string | null;
  }>;
  runs: Array<{
    date: string;
    phase: string;
    status: string;
    patients_scored: number;
    wearable_patients_synced: number;
    failures: string[];
  }>;
}
