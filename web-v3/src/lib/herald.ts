// Client for the v1 workflow APIs: notifications, BP alerts, schedule + prep brief, inbox, notes,
// digest settings and the patient portal. Same-origin requests through the Next.js rewrite.

export class HeraldError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

async function call<T>(path: string, init?: { method?: string; body?: unknown; form?: FormData }): Promise<T> {
  const method = init?.method || (init?.body !== undefined || init?.form ? "POST" : "GET");
  const res = await fetch(path, {
    method,
    credentials: "same-origin",
    headers: init?.body !== undefined ? { "Content-Type": "application/json" } : undefined,
    body: init?.form ?? (init?.body !== undefined ? JSON.stringify(init.body) : undefined),
  });
  const payload = await res.json().catch(() => null);
  if (!res.ok || payload === null) {
    const detail = typeof payload?.detail === "string" ? payload.detail
      : res.status >= 500 || payload === null ? "Herald Health is temporarily unavailable. Try again."
      : `Request failed (HTTP ${res.status}).`;
    throw new HeraldError(res.status, detail);
  }
  return payload as T;
}

// ---------- notifications ----------
export interface ClinicianNotice {
  id: string; kind: string; title: string; body: string; link: string; created_at: string; read_at: string | null;
}
export const getNotifications = () => call<{ unread: number; notifications: ClinicianNotice[] }>("/api/v1/doctor/me/notifications");
export const markNotificationRead = (id: string) => call(`/api/v1/doctor/me/notifications/${encodeURIComponent(id)}/read`, { body: {} });

// ---------- digest settings ----------
export type Channel = "web" | "email" | "sms";
export type StaffRole = "clinician" | "care_coordinator" | "on_call";
export interface DigestSettings {
  channels: Channel[]; email: string | null; phone_e164: string | null;
  sms_only_when_action_required: boolean; role: StaffRole;
}
export const getDigestSettings = () => call<DigestSettings>("/api/v1/doctor/me/digest-settings");
export const saveDigestSettings = (s: DigestSettings) => call<DigestSettings>("/api/v1/doctor/me/digest-settings", { method: "PUT", body: s });

// ---------- BP alerts ----------
export interface BPAlert {
  id: string; patient_id: string; patient_name: string; kind: "urgent" | "trend"; status: string;
  opened_at: string; last_notified_on: string | null;
  details: {
    systolic?: number; diastolic?: number; measured_at?: string; reasons?: string[];
    mean_systolic?: number; mean_diastolic?: number; days_with_readings?: number;
    systolic_slope_per_day?: number; first_day?: string; last_day?: string;
  };
}
export const getAlerts = (status: "open" | "resolved" = "open") => call<{ alerts: BPAlert[] }>(`/api/v1/doctor/alerts?status=${status}`);
export const resolveAlert = (id: string) => call<{ status: string }>(`/api/v1/doctor/alerts/${encodeURIComponent(id)}/resolve`, { body: {} });

// ---------- schedule + prep brief ----------
export interface PrepBrief {
  patient: { patient_id: string; full_name: string; age: number };
  blood_pressure: {
    readings_14d: number; days_with_readings_14d: number;
    average_14d: { systolic: number; diastolic: number } | null;
    average_7d?: { systolic: number; diastolic: number; days: number } | null;
    since_last_visit?: { last_visit: string; systolic_then: number | null; systolic_change: number | null } | null;
    latest: { systolic: number; diastolic: number; measured_at: string; source: string | null } | null;
  };
  weight: { latest: { weight: number; unit: string; measured_at: string } | null };
  wearable: { synced_days_21d: number; sources: { provider: string; status: string; latest_day: string | null }[] };
  triage: { tier: string; summary_date: string; headline: string; priority_score: number } | null;
  open_alerts: { id: string; kind: string; opened_at: string }[];
  open_followups?: { id: string; title: string; due_on: string }[];
  latest_checkin: { date: string; symptoms: string[]; note: string | null } | null;
  talking_points: string[];
  agent?: { id: string; status: "pending" | "approved"; what_changed: string; next_step: string; step_id: string | null; options: string[] } | null;
  disclaimer: string;
}
export interface ScheduledVisit {
  appointment_id: string; scheduled_start: string; duration_minutes: number; visit_type: string; status: string;
  room_label: string | null; clinician_id: string; clinician_name: string; source: string; prep: PrepBrief;
}
export const getScheduleDay = (visitDate: string) =>
  call<{ visit_date: string; visits: ScheduledVisit[] }>(`/api/v1/doctor/schedule/day?visit_date=${visitDate}`);
export const importScheduleCsv = (file: File) => {
  const form = new FormData();
  form.append("file", file);
  return call<{ scheduled: number; results: { status: string; row?: number; patient_ref?: string; detail?: string }[] }>(
    "/api/v1/doctor/schedule/import-csv", { form });
};
export const linkPatientId = (patientId: string, system: string, value: string) =>
  call(`/api/v1/doctor/patients/${encodeURIComponent(patientId)}/external-ids`, { method: "PUT", body: { system, value } });

// ---------- inbox, messages, notes ----------
export interface PortalMessage {
  id: string; author_type: "patient" | "staff"; author_name: string; body: string; created_at: string;
  read_by_patient_at: string | null; read_by_staff_at: string | null;
}
export interface InboxThread { patient_id: string; patient_name: string; last_message_at: string; unread: number }
export interface ClinicNote { id: string; title: string; body: string; author_name: string; created_at: string; shared_with_patient?: boolean }
export const getInbox = () => call<{ threads: InboxThread[] }>("/api/v1/doctor/inbox");
export const getStaffThread = (pid: string) => call<{ messages: PortalMessage[] }>(`/api/v1/doctor/patients/${encodeURIComponent(pid)}/messages`);
export const sendStaffMessage = (pid: string, body: string, aiDrafted: boolean) =>
  call<PortalMessage>(`/api/v1/doctor/patients/${encodeURIComponent(pid)}/messages`, { body: { body, ai_drafted: aiDrafted } });
export const draftReply = (pid: string) =>
  call<{ draft: string; source: string; note: string }>(`/api/v1/doctor/patients/${encodeURIComponent(pid)}/messages/draft`, { body: {} });
export const getStaffNotes = (pid: string) => call<{ notes: ClinicNote[] }>(`/api/v1/doctor/patients/${encodeURIComponent(pid)}/notes`);
export const addStaffNote = (pid: string, note: { title: string; body: string; shared_with_patient: boolean }) =>
  call<ClinicNote>(`/api/v1/doctor/patients/${encodeURIComponent(pid)}/notes`, { body: note });

// ---------- patient portal ----------
export interface MyData {
  days: number; through: string;
  summary: { bp_average_14d: { systolic: number; diastolic: number; readings: number } | null; resting_hr_average_21d: number | null };
  blood_pressure: { measured_at: string; systolic: number; diastolic: number; source: string | null }[];
  weight: { measured_at: string; weight: number; unit: string }[];
  recovery: { date: string; resting_hr_bpm: number | null; hrv_ms: number | null; sleep_minutes: number | null; spo2_pct: number | null; source: string }[];
  home: {
    week_average: { systolic: number; diastolic: number } | null; goal: { systolic: number; diastolic: number };
    at_goal: boolean | null; days_measured: number; days_in_week: number; status: string; next_step: string; alert_notice: string | null;
  };
  language?: "en" | "es";
}
export const getMyData = (days = 30) => call<MyData>(`/api/v1/patient/my-data?days=${days}`);
export const getMyMessages = () => call<{ messages: PortalMessage[]; notice: string }>("/api/v1/patient/messages");
export const sendMyMessage = (body: string) => call<PortalMessage>("/api/v1/patient/messages", { body: { body } });
export const getMyNotes = () => call<{ notes: ClinicNote[] }>("/api/v1/patient/notes");
export const askAssistant = (question: string) =>
  call<{ answer: string; source: string; disclaimer: string }>("/api/v1/patient/assistant", { body: { question } });
export const exchangeInvite = (token: string) => call<{ status: string }>("/api/v1/onboarding/exchange", { body: { token } });
export const requestSignInLink = (phone: string) => call<{ status: string }>("/api/v1/portal/sign-in-link", { body: { phone_e164: phone } });

// ---------- formatting ----------
export function fmtTime(iso: string) {
  return new Date(iso).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
}
export function fmtDateTime(iso: string) {
  return new Date(iso).toLocaleString([], { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" });
}
export function fmtDay(iso: string) {
  return new Date(iso.length === 10 ? iso + "T12:00:00" : iso).toLocaleDateString([], { month: "short", day: "numeric" });
}
export function todayIso() {
  const d = new Date();
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}

// ---------- clinic network (branding, admin, access log, security) ----------
export interface Branding {
  clinic_id: string; display_name: string; short_name: string; accent_color: string;
  logo_url: string | null; support_phone_e164: string | null; provisioned: boolean;
}
export interface BPAlertSettings {
  urgent_systolic?: number; urgent_diastolic?: number; trend_window_days?: number; trend_min_days?: number;
  elevated_mean_systolic?: number; elevated_mean_diastolic?: number;
  rising_slope_mmhg_per_day?: number; rising_half_delta_mmhg?: number; goal_systolic?: number; goal_diastolic?: number;
}
export interface ClinicProfile extends Branding {
  timezone: string; public_url: string; plan: string; status: string;
  enabled_providers: string[]; bp_alert_config: BPAlertSettings; created_by: string; updated_at: string;
}
export interface AuditEvent {
  at: string; actor_type: string; actor_id: string | null; actor_role: string | null; method: string;
  route: string; patient_id: string | null; status_code: number; request_id: string;
}
export interface ReadinessCheck { check: string; ok: boolean; detail: string; severity: "required" | "recommended" }
export const getBranding = () => call<Branding>("/api/v1/clinic/branding");
export const getClinicProfile = () => call<ClinicProfile>("/api/v1/admin/clinic");
export const saveClinicProfile = (p: Partial<ClinicProfile>) => call<ClinicProfile>("/api/v1/admin/clinic", { method: "PUT", body: p });
export const getAuditLog = (patientId?: string) =>
  call<{ events: AuditEvent[] }>(`/api/v1/admin/audit?limit=200${patientId ? `&patient_id=${encodeURIComponent(patientId)}` : ""}`);
export const getSecurityPosture = () => call<{ ready: boolean; checks: ReadinessCheck[] }>("/api/v1/admin/security-posture");

// ---------- browser push ----------
export interface PushStatus { enabled: boolean; public_key: string | null; devices: number }
export const getPushStatus = () => call<PushStatus>("/api/v1/doctor/me/push");
export const savePushSubscription = (sub: PushSubscriptionJSON) =>
  call<{ status: string }>("/api/v1/doctor/me/push/subscriptions", { body: { endpoint: sub.endpoint, keys: sub.keys } });
export const removePushSubscription = (endpoint: string) =>
  call<{ status: string }>("/api/v1/doctor/me/push/unsubscribe", { body: { endpoint } });
export const sendTestPush = () => call<{ sent: number; failed: number }>("/api/v1/doctor/me/push/test", { body: {} });

function vapidKeyBytes(base64url: string) {
  const padded = (base64url + "=".repeat((4 - (base64url.length % 4)) % 4)).replace(/-/g, "+").replace(/_/g, "/");
  const raw = atob(padded);
  return Uint8Array.from(raw, (c) => c.charCodeAt(0));
}

export function pushSupported() {
  return typeof window !== "undefined" && "serviceWorker" in navigator && "PushManager" in window && "Notification" in window;
}

/** Asks the browser for permission and registers this device for Herald notifications. */
export async function enableBrowserPush(publicKey: string) {
  if (!pushSupported()) throw new HeraldError(400, "This browser can't show notifications. On iPhone, add Herald to the Home Screen first.");
  const permission = await Notification.requestPermission();
  if (permission !== "granted") throw new HeraldError(403, "Notifications are blocked for this site. Allow them in the browser's site settings.");
  const registration = await navigator.serviceWorker.register("/sw.js");
  await navigator.serviceWorker.ready;
  const existing = await registration.pushManager.getSubscription();
  const sub = existing || await registration.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: vapidKeyBytes(publicKey) });
  await savePushSubscription(sub.toJSON());
}

export async function disableBrowserPush() {
  if (!pushSupported()) return;
  const registration = await navigator.serviceWorker.getRegistration("/sw.js");
  const sub = await registration?.pushManager.getSubscription();
  if (sub) {
    await removePushSubscription(sub.endpoint).catch(() => undefined);
    await sub.unsubscribe();
  }
}

export async function browserPushActive() {
  if (!pushSupported()) return false;
  const registration = await navigator.serviceWorker.getRegistration("/sw.js");
  return Boolean(await registration?.pushManager.getSubscription());
}

// ---------- Google / Outlook calendars ----------
export interface CalendarFeed {
  id: string; provider: "google" | "outlook" | "ics"; label: string; address: string; created_at: string;
  last_synced_at: string | null;
  last_result: { status?: string; detail?: string; scheduled?: number; skipped_no_mrn?: number; unmatched_mrns?: string[] };
}
export interface CalendarSync { scheduled: number; skipped_no_mrn: number; unmatched_mrns: string[]; cancelled: number }
export const getCalendarFeeds = () => call<{ calendars: CalendarFeed[]; mrn_hint: string }>("/api/v1/doctor/me/calendar-feeds");
export const addCalendarFeed = (url: string, label?: string) =>
  call<CalendarFeed & { sync: CalendarSync }>("/api/v1/doctor/me/calendar-feeds", { body: { url, label: label || null } });
export const syncCalendarFeed = (id: string) =>
  call<CalendarFeed & { sync: CalendarSync }>(`/api/v1/doctor/me/calendar-feeds/${encodeURIComponent(id)}/sync`, { body: {} });
export const removeCalendarFeed = (id: string) =>
  call<{ status: string }>(`/api/v1/doctor/me/calendar-feeds/${encodeURIComponent(id)}`, { method: "DELETE" });

// ---------- care management: roster, chart, tags, tasks, templates, time log, signals ----------
export type RosterRow = {
  patient_id: string; name: string; age: number; tags: string[]; assigned_clinician_id: string; tier: string | null;
  bp_avg_14d: { systolic: number; diastolic: number } | null; bp_days_14d: number;
  resting_hr: number | null; hrv: number | null; sleep_minutes: number | null; steps_7d: number | null;
  weight: number | null; spo2: number | null; last_data_at: string | null;
  open_alerts: number; unread_messages: number; open_tasks: number; next_visit: string | null;
  needs_treatment_decision?: boolean;
} & Preventive;
export interface Preventive {
  bp_7d: { systolic: number; diastolic: number | null; days: number } | null;
  bp_target: { systolic: number; diastolic: number }; bp_at_target: boolean | null;
  bp_trend: "up" | "down" | "flat" | null; bp_trend_per_week: number | null; bp_variability_sd: number | null;
  reading_days_30: number; days_since_reading: number | null;
  followups_overdue: number; followup_overdue_days: number;
  resting_hr_vs_baseline_pct: number | null; weight_change_30d: number | null; weight_change_90d: number | null;
  steps_7d: number | null; steps_target: number;
  next_action: string | null; next_action_why: string;
}
export const getRoster = (tag?: string) =>
  call<{ as_of: string; patients: RosterRow[] }>(`/api/v1/doctor/patients/roster${tag ? `?tag=${encodeURIComponent(tag)}` : ""}`);
export const getTags = () => call<{ tags: { tag: string; patients: number }[] }>("/api/v1/doctor/tags");
export const setPatientTags = (pid: string, tags: string[]) =>
  call<{ tags: string[] }>(`/api/v1/doctor/patients/${encodeURIComponent(pid)}/tags`, { method: "PUT", body: { tags } });

export interface MetricCard {
  label: string; unit: string; latest: { date: string; value: number } | null; average: number | null;
  previous_average: number | null; change_pct: number | null; days_with_data: number; min: number | null; max: number | null;
  series: { date: string; value: number }[];
}
export interface CareTask {
  id: string; patient_id: string | null; patient_name?: string | null; title: string; detail: string | null;
  assignee_id: string; assignee_name: string; due_on: string; status: "open" | "done"; source: string; overdue?: boolean;
}
export interface TimeEntry { id: string; logged_on: string; minutes: number; activity: string; note: string | null; staff_name: string }
export interface AlertHistoryItem { id: string; type: string; name: string; status: string; at: string; detail: Record<string, unknown> }
export interface PatientChart {
  patient: { patient_id: string; name: string; age: number; tags: string[]; assigned_clinician_id: string;
             language?: "en" | "es"; bp_goal_individual?: boolean; enrollment?: "enrolled" | "comparison" };
  preventive: Preventive;
  office_bp?: { date: string; systolic: number; diastolic: number | null }[];
  period_days: number; through: string; metrics: Record<string, MetricCard>; alert_history: AlertHistoryItem[];
  tasks: CareTask[]; time_log: { month_minutes: number; entries: TimeEntry[] };
  journal: { date: string; energy: number | null; stress: number | null; symptoms: string[]; lifestyle: string[]; note: string | null }[];
  visits: { appointment_id: string; start: string; visit_type: string; status: string; clinician_name: string }[];
}
export const getPatientChart = (pid: string, days = 30) =>
  call<PatientChart>(`/api/v1/doctor/patients/${encodeURIComponent(pid)}/chart?days=${days}`);
export const getPatientView = (pid: string) =>
  call<MyData & { patient_name: string }>(`/api/v1/doctor/patients/${encodeURIComponent(pid)}/patient-view`);

export const getTasks = (scope: "mine" | "all" = "mine", status: "open" | "done" = "open", patientId?: string) =>
  call<{ tasks: CareTask[] }>(`/api/v1/doctor/tasks?scope=${scope}&status=${status}${patientId ? `&patient_id=${encodeURIComponent(patientId)}` : ""}`);
export const createTask = (t: { title: string; patient_id?: string | null; due_on?: string; detail?: string }) =>
  call<CareTask>("/api/v1/doctor/tasks", { body: t });
export const completeTask = (id: string) => call<CareTask>(`/api/v1/doctor/tasks/${encodeURIComponent(id)}/complete`, { body: {} });

export interface NoteTemplateItem { id: string; name: string; category: string | null; title: string; body: string; team_shared: boolean; author_name: string }
export const getNoteTemplates = () => call<{ templates: NoteTemplateItem[] }>("/api/v1/doctor/note-templates");
export const createNoteTemplate = (t: { name: string; category?: string; title: string; body: string; team_shared: boolean }) =>
  call<NoteTemplateItem>("/api/v1/doctor/note-templates", { body: t });

export const logTime = (pid: string, e: { minutes: number; activity: string; note?: string }) =>
  call<TimeEntry>(`/api/v1/doctor/patients/${encodeURIComponent(pid)}/time-log`, { body: e });

export type RuleKind = "above" | "below" | "baseline_above_pct" | "baseline_below_pct";
export interface AlertRuleIn {
  name: string; metric: string; kind: RuleKind; value: number; streak_days: number; tag?: string | null;
  notify_role?: StaffRole; create_task?: boolean; enabled?: boolean;
}
export interface AlertRuleItem extends AlertRuleIn { id: string; metric_label: string; unit: string }
export const getAlertRules = () =>
  call<{ rules: AlertRuleItem[]; library: AlertRuleIn[]; metrics: { id: string; label: string; unit: string }[] }>("/api/v1/doctor/alert-rules");
export const createAlertRule = (r: AlertRuleIn) => call<AlertRuleItem>("/api/v1/admin/alert-rules", { body: r });
export const updateAlertRule = (id: string, r: AlertRuleIn) => call<AlertRuleItem>(`/api/v1/admin/alert-rules/${encodeURIComponent(id)}`, { method: "PUT", body: r });
export const deleteAlertRule = (id: string) => call<{ status: string }>(`/api/v1/admin/alert-rules/${encodeURIComponent(id)}`, { method: "DELETE" });
export interface RuleAlertItem { id: string; rule_id: string; rule_name: string; patient_id: string; patient_name: string; on_date: string; value: number; detail: string; status: string }
export const getRuleAlerts = (status: "open" | "acknowledged" = "open") => call<{ alerts: RuleAlertItem[] }>(`/api/v1/doctor/rule-alerts?status=${status}`);
export const acknowledgeRuleAlert = (id: string) => call<{ status: string }>(`/api/v1/doctor/rule-alerts/${encodeURIComponent(id)}/acknowledge`, { body: {} });

export function patientHref(pid: string) { return `/patient?id=${encodeURIComponent(pid)}`; }
export function fmtMetric(value: number | null | undefined, unit?: string) {
  if (value == null) return "—";
  if (unit === "min") return `${Math.floor(value / 60)}h ${Math.round(value % 60)}m`;
  return `${Number.isInteger(value) ? value : value.toFixed(1)}`;
}

// ---------- assessments ----------
export interface AssessmentQuestion {
  id: string; text: string; type: "choice" | "multi" | "number" | "scale" | "text"; required?: boolean; scored?: boolean;
  options?: { value: string | number; label: string }[]; min?: number; max?: number; stem?: string;
}
export interface AssessmentFormInfo {
  key: string; name: string; description?: string; category: string; minutes: number; questions: AssessmentQuestion[];
  scored: boolean; source: "library" | "clinic"; enabled?: boolean;
}
export interface AssessmentItem {
  id: string; patient_id: string; patient_name?: string; form_key: string; form_name: string; due_on: string;
  repeat_every_days: number | null; status: "assigned" | "completed" | "cancelled"; assigned_by_name: string;
  created_at: string; completed_at: string | null; score: number | null; band: string | null; flags: string[];
  reviewed_at: string | null; source: "portal" | "recorded" | "imported"; source_note: string | null; document_id: string | null;
}
export type ScoreTrends = Record<string, { date: string; score: number; band: string | null }[]>;
export const getAssessmentForms = () => call<{ forms: AssessmentFormInfo[] }>("/api/v1/doctor/assessments/forms");
export const getPatientAssessments = (pid: string) =>
  call<{ assessments: AssessmentItem[]; score_trends: ScoreTrends }>(`/api/v1/doctor/patients/${encodeURIComponent(pid)}/assessments`);
export const assignAssessment = (pid: string, a: { form_key: string; due_on?: string; repeat_every_days?: number | null; notify_patient: boolean }) =>
  call<AssessmentItem & { patient_texted: boolean }>(`/api/v1/doctor/patients/${encodeURIComponent(pid)}/assessments`, { body: a });
export const recordPastAssessment = (pid: string, a: { form_key: string; completed_on: string; total_score?: number; answers?: Record<string, unknown>; note?: string }) =>
  call<AssessmentItem>(`/api/v1/doctor/patients/${encodeURIComponent(pid)}/assessments/record`, { body: a });
export const attachAssessmentScan = (id: string, file: File) => {
  const form = new FormData(); form.append("file", file);
  return call<{ document_id: string }>(`/api/v1/doctor/assessments/${encodeURIComponent(id)}/document`, { form });
};
export const getAssessmentDetail = (id: string) =>
  call<AssessmentItem & { answers: Record<string, unknown>; form: AssessmentFormInfo }>(`/api/v1/doctor/assessments/${encodeURIComponent(id)}`);
export const reviewAssessment = (id: string) => call<AssessmentItem>(`/api/v1/doctor/assessments/${encodeURIComponent(id)}/review`, { body: {} });
export const cancelAssessment = (id: string) => call<AssessmentItem>(`/api/v1/doctor/assessments/${encodeURIComponent(id)}/cancel`, { body: {} });
export const getAssessmentQueue = () => call<{ to_review: AssessmentItem[] }>("/api/v1/doctor/assessments");
export interface ImportResult { preview: boolean; ready?: number; imported?: number; rows: { row: number; patient_id: string; form: string; completed_on: string }[]; skipped: { row: number; reason: string }[] }
export const importAssessments = (file: File, preview: boolean) => {
  const form = new FormData(); form.append("file", file); form.append("preview", String(preview));
  return call<ImportResult>("/api/v1/doctor/assessments/import", { form });
};
export const getAssessmentLibrary = () => call<{ library: AssessmentFormInfo[] }>("/api/v1/admin/assessments/library");
export const setAssessmentLibrary = (enabled: string[]) =>
  call<{ library: AssessmentFormInfo[] }>("/api/v1/admin/assessments/library", { method: "PUT", body: { enabled } });
export const scanUrl = (documentId: string) => `/api/v1/doctor/patient-documents/${encodeURIComponent(documentId)}/file`;

// patient side
export const getMyAssessments = () => call<{ waiting: { id: string; name: string; minutes: number; due_on: string; questions: number }[] }>("/api/v1/patient/assessments");
export const getMyAssessment = (id: string) =>
  call<{ id: string; name: string; minutes: number; questions: AssessmentQuestion[] }>(`/api/v1/patient/assessments/${encodeURIComponent(id)}`);
export const submitMyAssessment = (id: string, answers: Record<string, unknown>) =>
  call<{ status: string; message: string; urgent_instructions: string[] }>(`/api/v1/patient/assessments/${encodeURIComponent(id)}`, { body: { answers } });

// ---------- labs ----------
export interface LabValue {
  id: string; code: string; name: string; value: number | null; value_text: string | null; unit: string | null;
  ref_low: number | null; ref_high: number | null; ref_text: string | null; flag: "L" | "H" | "N" | "A" | null;
  collected_at: string; source: string; status: "final" | "draft"; document_id: string | null;
}
export interface LabPoint { date: string; value: number | null; flag: LabValue["flag"]; source: string; ref_low: number | null; ref_high: number | null }
export interface LabMarker { code: string; name: string; plain_name: string; unit: string | null; latest: LabPoint; history: LabPoint[] }
export interface LabDocumentInfo { id: string; filename: string; pages: number; status: string; extracted: number; lab_name: string | null; uploaded_at: string }
export interface PatientLabs {
  markers: LabMarker[]; drafts: LabValue[]; documents: LabDocumentInfo[];
  known_markers: { code: string; name: string; unit: string }[]; ehr_connected: boolean;
}
export const getPatientLabs = (pid: string) => call<PatientLabs>(`/api/v1/doctor/patients/${encodeURIComponent(pid)}/labs`);
export const addLab = (pid: string, l: { code: string; value: number; collected_on: string; unit?: string }) =>
  call<LabValue>(`/api/v1/doctor/patients/${encodeURIComponent(pid)}/labs`, { body: l });
export const uploadLabPdf = (pid: string, file: File) => {
  const form = new FormData(); form.append("file", file);
  return call<{ document_id: string; drafts: LabValue[]; collected_on: string; collected_on_found: boolean; lab_name: string | null; note: string }>(
    `/api/v1/doctor/patients/${encodeURIComponent(pid)}/lab-documents`, { form });
};
export const confirmLab = (id: string, edits: { value?: number; collected_on?: string } = {}) =>
  call<LabValue>(`/api/v1/doctor/labs/${encodeURIComponent(id)}/confirm`, { body: edits });
export const discardLab = (id: string) => call<{ status: string }>(`/api/v1/doctor/labs/${encodeURIComponent(id)}`, { method: "DELETE" });
export const syncLabs = (pid: string) => call<{ status: string; results?: number }>(`/api/v1/doctor/patients/${encodeURIComponent(pid)}/labs/sync`, { body: {} });
export const labPdfUrl = (documentId: string) => `/api/v1/doctor/lab-documents/${encodeURIComponent(documentId)}/file`;
export const getMyLabs = () => call<{ markers: LabMarker[]; note: string }>("/api/v1/patient/my-labs");

// ---------- Dexcom / glucose ----------
export interface GlucoseSummary {
  days_with_data: number; mean_mg_dl: number; gmi_pct: number; time_in_range_pct: number; time_below_pct: number;
  time_very_low_pct: number; time_above_pct: number; cv_pct: number | null; wear_pct: number;
}
export interface PatientGlucose {
  connection: { status: string; connected_at: string; synced_through: string | null; last_error: string | null } | null;
  summary: GlucoseSummary | null;
  targets: { time_in_range_pct: number; time_below_pct: number; time_very_low_pct: number; cv_pct: number };
  days: { day: string; mean_mg_dl: number; time_in_range_pct: number; time_below_pct: number; time_above_pct: number; readings: number }[];
}
export const getPatientGlucose = (pid: string, days = 14) =>
  call<PatientGlucose>(`/api/v1/doctor/patients/${encodeURIComponent(pid)}/glucose?days=${days}`);
export interface MyDexcom {
  available: boolean; status: "not_connected" | "active" | "needs_reconnect" | "revoked"; synced_through: string | null;
  latest_day: { day: string; time_in_range_pct: number; mean_mg_dl: number } | null;
}
export const getMyDexcom = () => call<MyDexcom>("/api/v1/patient/dexcom");
export const connectDexcom = () => call<{ authorize_url: string }>("/api/v1/patient/dexcom/connect", { body: {} });
export const disconnectDexcom = () => call<{ status: string }>("/api/v1/patient/dexcom/disconnect", { body: {} });

// ---------- BP goal and language ----------
export const setBPGoal = (pid: string, goal: { systolic: number | null; diastolic: number | null }) =>
  call<{ goal: { systolic: number; diastolic: number }; individual: boolean }>(`/api/v1/doctor/patients/${encodeURIComponent(pid)}/bp-goal`, { method: "PUT", body: goal });
export type PatientLanguage = "en" | "es";
export const setPatientLanguage = (pid: string, language: PatientLanguage) =>
  call<{ language: PatientLanguage }>(`/api/v1/doctor/patients/${encodeURIComponent(pid)}/language`, { method: "PUT", body: { language } });
export const setMyLanguage = (language: PatientLanguage) => call<{ language: PatientLanguage }>("/api/v1/patient/language", { method: "PUT", body: { language } });

// ---------- cohort dashboard ----------
export interface CohortRow {
  patient_id: string; name: string; age: number; tags: string[]; bp_7d: { systolic: number; diastolic: number | null } | null;
  goal: { systolic: number; diastolic: number }; at_goal: boolean | null; band: string; trend_per_week: number | null;
  reading_days_30: number; days_since_reading: number | null; followups_overdue: number; open_alerts: number; next_step: string;
}
export interface CohortDashboard {
  through: string; patients: number;
  bp: { patients_with_readings_7d: number; no_readings_7d: number; at_goal: number; at_goal_pct: number | null;
        bands: { band: string; patients: number; pct: number | null }[]; trending_up: number;
        weekly_at_goal: { week_ending: string; patients_with_readings: number; at_goal_pct: number | null }[] };
  adherence: { threshold_days: number; adherent: number; adherent_pct: number | null; median_reading_days_30: number | null };
  follow_up: { patients_overdue: number; tasks_overdue: number; patients_with_open_alerts: number };
  wearables: { synced_7d: number; synced_7d_pct: number | null; patients_with_steps: number; meeting_steps_target: number;
               meeting_steps_target_pct: number | null; steps_target: number };
  labs: { code: string; name: string; patients_tested: number; not_tested_12m: number; in_range: number; in_range_pct: number | null; out_of_range: number }[];
  assessments: { phq9_patients: number; phq9_bands: { band: string; patients: number }[]; sent_90d: number; completed_90d: number;
                 completion_pct: number | null; overdue: number };
  glucose: { patients_with_cgm: number; tir_at_least_70: number; tir_at_least_70_pct: number | null };
  above_goal: CohortRow[]; no_recent_readings: CohortRow[];
}
export const getCohortDashboard = (f: { tag?: string; clinician?: string; age_min?: number; age_max?: number } = {}) => {
  const q = new URLSearchParams();
  Object.entries(f).forEach(([k, v]) => { if (v !== undefined && v !== "" && v !== null) q.set(k, String(v)); });
  return call<CohortDashboard>(`/api/v1/doctor/cohorts/dashboard${q.toString() ? `?${q}` : ""}`);
};

// ---------- staff ----------
export type StaffAccessRole = "admin" | "clinician" | "coordinator";
export interface StaffMemberInfo {
  id: string; clinician_id: string; name: string; email: string; phone_e164: string | null; role: StaffAccessRole; role_label: string;
  duty_role: StaffRole | null; duty_label: string | null; status: "invited" | "active" | "deactivated"; invited_by_name: string; created_at: string;
}
export const getStaff = () =>
  call<{ staff: StaffMemberInfo[]; sign_in: "cognito" | "local"; roles: Record<string, string>; duty_roles: Record<string, string> }>("/api/v1/admin/staff");
export const inviteStaff = (s: { name: string; email: string; phone_e164?: string | null; role: StaffAccessRole; duty_role: StaffRole }) =>
  call<StaffMemberInfo & { message: string }>("/api/v1/admin/staff", { body: s });
export const updateStaff = (id: string, s: Partial<{ name: string; phone_e164: string | null; role: StaffAccessRole; duty_role: StaffRole }>) =>
  call<StaffMemberInfo>(`/api/v1/admin/staff/${encodeURIComponent(id)}`, { method: "PUT", body: s });
export const deactivateStaff = (id: string) => call<StaffMemberInfo>(`/api/v1/admin/staff/${encodeURIComponent(id)}/deactivate`, { body: {} });
export const reactivateStaff = (id: string) => call<StaffMemberInfo>(`/api/v1/admin/staff/${encodeURIComponent(id)}/reactivate`, { body: {} });
export const resendStaffInvite = (id: string) => call<{ status: string }>(`/api/v1/admin/staff/${encodeURIComponent(id)}/resend-invite`, { body: {} });
export const getStaffDirectory = () => call<{ staff: { clinician_id: string; name: string; role: string }[] }>("/api/v1/doctor/staff");

// ---------- clinician agent ----------
export type AgentCitation = { id: string; kind: "reading" | "record" | "assessment" | "lab" | "protocol" | "guideline"; label: string; detail: string; strength: "supports" | "related" };
export type AgentSuggestion = {
  id: string; patient_id: string; patient_name?: string | null; created_at: string; trigger: string;
  status: "pending" | "approved" | "dismissed" | "superseded"; situation: string; situation_label: string;
  what_changed: string; why: { text: string; citation: AgentCitation }[];
  next_step: { text: string; step_id: string | null; options: string[]; protocol_version?: number };
  citations: AgentCitation[]; draft_kind: "clinic_note" | "visit_agenda" | "patient_message"; draft_text: string;
  language: string; generator: "rules" | "bedrock"; grounding: { checked?: boolean; result?: string; reason?: string; note?: string };
  final_text: string | null; edited: boolean | null; decided_by_name: string | null; decided_at: string | null; dismiss_reason: string | null;
};
export type TreatmentKind = "med_start" | "med_change" | "med_stop" | "no_change_reason" | "med_list";
export type ProtocolStep = { id: string; when: string; do: string; options: string[]; draft: AgentSuggestion["draft_kind"]; cites: string[] };
export type Protocol = {
  id: string; name: string; version: number; status: "draft" | "active" | "retired"; created_by_name: string; created_at: string; activated_at: string | null;
  rules: { min_valid_days: number; recheck_days: number; drug_preferences?: string | null; steps: ProtocolStep[] };
  document: { filename: string; size_bytes: number } | null;
};
export type Guideline = { id: string; source: string; version_date: string; section: string; text: string };
export type StudyMetrics = {
  as_of: string; patients: number;
  sbp_change_90d: { label: string; median_mmhg: number | null; dropped_5_or_more: number; n: number; not_yet_90_days: number; missing_readings: number };
  control_rate: { label: string; pct: number | null; n: number; excluded_too_few_readings: number };
  followups_closed_7d: { label: string; pct: number | null; n: number };
  days_to_treatment_decision: { label: string; median_days: number | null; n: number; still_open: number };
  staff_minutes_per_patient_month: { label: string; value: number | null; note: string };
  adherence_16_of_30: { label: string; pct: number | null; n: number };
  agent: { approved: number; approved_unedited: number; dismissed: number };
};
export const runAgent = (pid: string) => call<AgentSuggestion>(`/api/v1/doctor/patients/${encodeURIComponent(pid)}/agent/run`, { method: "POST", body: {} });
export const getPatientAgent = (pid: string) => call<{ suggestions: AgentSuggestion[]; can_approve: boolean }>(`/api/v1/doctor/patients/${encodeURIComponent(pid)}/agent`);
export const getAgentQueue = (status = "pending") => call<{ suggestions: AgentSuggestion[]; can_approve: boolean }>(`/api/v1/doctor/agent/suggestions?status=${status}`);
export const approveSuggestion = (id: string, final_text: string, treatment?: { kind: TreatmentKind; detail: string }) =>
  call<AgentSuggestion & { filed: Record<string, string> }>(`/api/v1/admin/agent/suggestions/${id}/approve`, { body: { final_text, treatment } });
export const dismissSuggestion = (id: string, reason: string) => call<AgentSuggestion>(`/api/v1/doctor/agent/suggestions/${id}/dismiss`, { body: { reason } });
export const recordTreatment = (pid: string, kind: TreatmentKind, detail: string, on_date?: string) =>
  call<{ id: string }>(`/api/v1/doctor/patients/${encodeURIComponent(pid)}/treatment-events`, { body: { kind, detail, on_date } });
export const getTreatmentEvents = (pid: string) =>
  call<{ events: { id: string; kind: TreatmentKind; on_date: string; detail: string; source: string }[] }>(`/api/v1/doctor/patients/${encodeURIComponent(pid)}/treatment-events`);
export const getProtocols = () => call<{ protocols: Protocol[]; conditions: Record<string, string>; guidelines: Guideline[]; can_edit: boolean }>("/api/v1/doctor/protocols");
export const createProtocol = (body: { name: string; min_valid_days: number; recheck_days: number; drug_preferences?: string; steps: ProtocolStep[] }) =>
  call<Protocol>("/api/v1/admin/protocols", { body });
export const activateProtocol = (id: string) => call<Protocol>(`/api/v1/admin/protocols/${id}/activate`, { method: "POST", body: {} });
export const uploadProtocolDocument = (id: string, file: File) => { const form = new FormData(); form.append("file", file); return call<{ document_id: string }>(`/api/v1/admin/protocols/${id}/document`, { form }); };
export const getStudyMetrics = () => call<StudyMetrics>("/api/v1/doctor/study/metrics");

// ---------- bulk import and comparison study ----------
export type PatientImportResult = { preview: boolean; format: string; notes: string[]; patients_new: number; patients_matched: number; office_bp: number; weight: number; labs: number; assessments: number;
  skipped: { row: number; reason: string }[]; skipped_count: number };
export const importPatients = (file: File, preview: boolean, defaultGroup: "enrolled" | "comparison") => {
  const form = new FormData(); form.append("file", file); form.append("preview", String(preview)); form.append("default_group", defaultGroup);
  return call<PatientImportResult>("/api/v1/admin/import/patients", { form });
};
export type ComparisonGroup = { patients: number; with_readings: number; no_readings: number;
  systolic_change: { median_mmhg: number | null; n: number; dropped_5_or_more: number; too_short: number };
  under_goal_latest: { pct: number | null; n: number };
  monthly_median_systolic: { month: string; systolic: number; patients_readings: number }[] };
export const getComparison = (setting: "office" | "home", months: number) =>
  call<{ setting: string; months: number; groups: { enrolled: ComparisonGroup; comparison: ComparisonGroup }; note: string }>(
    `/api/v1/doctor/study/comparison?setting=${setting}&months=${months}`);
export const getComparisonPatients = () => call<{ patients: { patient_id: string; name: string; age: number }[] }>("/api/v1/doctor/study/comparison/patients");

// ---------- direct lab feeds ----------
export type LabFeedItem = { id: string; lab: "quest" | "labcorp" | "other"; label: string; account_number: string | null; transport: "https" | "s3";
  s3_prefix: string | null; status: "active" | "paused"; created_at: string; last_received_at: string | null; last_error: string | null; endpoint: string | null };
export const getLabFeeds = () => call<{ feeds: LabFeedItem[]; s3_bucket_configured: boolean }>("/api/v1/admin/lab-feeds");
export const createLabFeed = (body: { lab: string; account_number?: string; transport: string }) =>
  call<LabFeedItem & { token: string | null }>("/api/v1/admin/lab-feeds", { body });
export const labFeedAction = (id: string, action: "pause" | "resume" | "rotate-token") =>
  call<LabFeedItem & { token?: string }>(`/api/v1/admin/lab-feeds/${id}/${action}`, { method: "POST", body: {} });
export type LabInboxItem = { id: string; received_at: string; lab: string; tests: string[]; abnormal: number; collected: string | null;
  identifiers: string[]; birth_date: string | null; candidates: string[] };
export const getLabInbox = () => call<{ messages: LabInboxItem[] }>("/api/v1/doctor/lab-inbox");
export const matchLabMessage = (id: string, patient_id: string, remember_identifier?: string) =>
  call<{ filed: number }>(`/api/v1/doctor/lab-inbox/${id}/match`, { body: { patient_id, remember_identifier } });

// ---------- Herald Commons (cross-clinic forum) ----------
export type ForumPostItem = { id: string; community: string; kind: "discussion" | "protocol" | "study"; title: string; clinic_name: string;
  author_name: string; created_at: string; score: number; comments: number; my_vote: number; own_clinic: boolean; status: string; excerpt: string };
export type ForumComment = { id: string; parent_id: string | null; body: string; clinic_name: string; author_name: string; created_at: string;
  score: number; my_vote: number; own_clinic: boolean };
export type ForumPostFull = ForumPostItem & { body: string; attachment: { type: "protocol"; name: string; version: number; rules: Protocol["rules"] }
  | { type: "study"; metrics: Record<string, string | number | null> } | null; comment_list: ForumComment[] };
export const getForumPosts = (p: { community?: string; sort?: string; q?: string }) => {
  const q = new URLSearchParams(); Object.entries(p).forEach(([k, v]) => { if (v) q.set(k, v); });
  return call<{ posts: ForumPostItem[]; communities: Record<string, string> }>(`/api/v1/forum/posts?${q}`);
};
export const getForumPost = (id: string) => call<ForumPostFull>(`/api/v1/forum/posts/${id}`);
export const createForumPost = (body: { community: string; title: string; body: string; no_patient_details: boolean; share_protocol_id?: string; share_study?: boolean }) =>
  call<ForumPostFull>("/api/v1/forum/posts", { body });
export const commentForum = (id: string, body: string, parent_id?: string) => call<{ id: string }>(`/api/v1/forum/posts/${id}/comments`, { body: { body, parent_id } });
export const voteForum = (id: string, value: -1 | 0 | 1) => call<{ score: number; my_vote: number }>(`/api/v1/forum/items/${id}/vote`, { body: { value } });
export const reportForum = (id: string) => call<{ reported: boolean }>(`/api/v1/forum/items/${id}/report`, { method: "POST", body: {} });
export const removeForum = (id: string) => call<{ removed: boolean }>(`/api/v1/forum/items/${id}/remove`, { method: "POST", body: {} });

// ---------- real-device test ----------
export type DeviceCheckStep = { key: string; label: string; status: "pass" | "waiting" | "todo" | "fail"; detail: string; at: string | null; fix: string | null };
export type DeviceCheck = { patient_id: string; name: string; checked_at: string; steps: DeviceCheckStep[]; passed: number; total: number; all_passed: boolean };
export const getDeviceCheck = (pid: string, sources: string[]) =>
  call<DeviceCheck>(`/api/v1/doctor/patients/${encodeURIComponent(pid)}/device-check?sources=${sources.join(",")}`);
export const scoreNow = (pid: string) => call<{ scored: string }>(`/api/v1/doctor/patients/${encodeURIComponent(pid)}/device-check/score`, { method: "POST", body: {} });
