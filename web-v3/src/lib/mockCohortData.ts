import { DailyPoint, PatientRecord } from "./types";

function build21DaySeries(config: {
  rhrBase: number;
  hrvBase: number;
  respBase: number;
  spo2Base: number;
  wearVerified: boolean;
  driftType: "3d_viral" | "acute_spo2" | "post_race_buffer" | "watch_alcohol" | "stable" | "short_cal" | "missing_today";
}): DailyPoint[] {
  const points: DailyPoint[] = [];
  const start = new Date("2026-11-11T12:00:00Z");

  for (let i = 0; i < 21; i++) {
    const d = new Date(start.getTime() + i * 86400000);
    const iso = d.toISOString().slice(0, 10);
    const wave = Math.sin(i * 0.9);
    const wave2 = Math.cos(i * 1.3);

    if (config.driftType === "short_cal" && i < 17) {
      points.push({
        date: iso,
        rhr: null,
        hrv: null,
        resp: null,
        spo2: null,
        tempDelta: null,
        sleepMins: null,
        wearHours: null,
        symptoms: [],
        lifestyle: [],
      });
      continue;
    }

    if (config.driftType === "missing_today" && i === 20) {
      points.push({
        date: iso,
        rhr: null,
        hrv: null,
        resp: null,
        spo2: null,
        tempDelta: null,
        sleepMins: null,
        wearHours: null,
        symptoms: [],
        lifestyle: [],
      });
      continue;
    }

    let rhr = Number((config.rhrBase + wave * 1.3).toFixed(1));
    let hrv = Number((config.hrvBase + wave2 * 3.4).toFixed(1));
    let resp = Number((config.respBase + wave * 0.35).toFixed(1));
    let spo2 = Number(Math.min(99.2, config.spo2Base + wave2 * 0.4).toFixed(1));
    let tempDelta = Number((wave * 0.08).toFixed(2));
    let sleepMins = Math.round(430 + wave2 * 22);
    const wearHours = config.wearVerified ? Number((21.8 + (i % 3) * 0.6).toFixed(1)) : 0;
    let symptoms: string[] = [];
    let lifestyle: string[] = [];

    // Nov 28 Winslow 5K Race Day marker
    if (iso === "2026-11-28") {
      lifestyle = ["Winslow 5K Race"];
    }

    if (config.driftType === "3d_viral" && i >= 18) {
      const step = i - 17; // 1, 2, 3
      rhr = Number((config.rhrBase + 4.5 + step * 2.0).toFixed(1));
      hrv = Number((config.hrvBase - (8.0 + step * 3.2)).toFixed(1));
      resp = Number((config.respBase + 1.1 + step * 0.55).toFixed(1));
      spo2 = Number((95.9 - step * 0.25).toFixed(1));
      tempDelta = Number((0.35 + step * 0.18).toFixed(2));
      sleepMins = 375;
      if (i >= 19) symptoms = ["Chills", "Sore Throat"];
    } else if (config.driftType === "acute_spo2" && i === 20) {
      rhr = Number((config.rhrBase + 5.0).toFixed(1));
      hrv = Number((config.hrvBase - 3.8).toFixed(1));
      resp = Number((config.respBase + 2.4).toFixed(1));
      spo2 = 88.4;
      tempDelta = 0.28;
      symptoms = ["Fatigue", "Nasal Congestion"];
    } else if (config.driftType === "post_race_buffer" && i === 20) {
      rhr = Number((config.rhrBase + 7.5).toFixed(1));
      hrv = Number((config.hrvBase - 22.0).toFixed(1));
      resp = Number((config.respBase + 1.4).toFixed(1));
      tempDelta = 0.45;
      lifestyle = ["Hard Track Intervals"];
    } else if (config.driftType === "watch_alcohol" && i >= 19) {
      rhr = Number((config.rhrBase + 3.8).toFixed(1));
      hrv = Number((config.hrvBase - 10.5).toFixed(1));
      sleepMins = 355;
      if (i === 20) lifestyle = ["Late Meal", "Alcohol (2 glasses)"];
    }

    const pt: DailyPoint = {
      date: iso,
      rhr,
      hrv,
      resp,
      spo2,
      tempDelta,
      sleepMins,
      wearHours,
      symptoms,
      lifestyle,
    };

    if (config.driftType === "3d_viral" && iso === "2026-12-01") {
      pt.spotBpSys = 122;
      pt.spotBpDia = 80;
      pt.spotBpQuality = "motion flagged";
      pt.spotWeight = 159.5;
      pt.spotWeightUnit = "lb";
    } else if (config.driftType === "3d_viral" && iso === "2026-11-30") {
      pt.spotWeight = 72.6;
      pt.spotWeightUnit = "kg";
    } else if (config.driftType === "stable" && iso === "2026-12-01") {
      pt.spotBpSys = 116;
      pt.spotBpDia = 74;
      pt.spotBpQuality = "ok";
    }

    points.push(pt);
  }
  return points;
}

export const INITIAL_COHORT_PATIENTS: PatientRecord[] = [
  {
    patientId: "pat_02_acute",
    fullName: "Elena Rostova",
    age: 54,
    phoneE164: "+18565550102",
    assignedClinicianId: "dr_patel_01",
    assignedClinicianName: "Dr. Arjun Patel, MD",
    tags: ["Winslow 5K Cohort", "Sleep Apnea Risk"],
    primaryProvider: "ow:oura",
    primaryDeviceLabel: "Oura Ring Gen 4",
    tier: "ACTION_REQUIRED",
    priorityScore: 90,
    streakDays: 1,
    callStatus: "PENDING_OUTREACH",
    headlineSummary: "ACUTE GUARDRAIL: Overnight SpO2 dropped to 88.4% (<90%)",
    triggeredReasons: [
      "ACUTE GUARDRAIL: Overnight SpO2 dropped to 88.4% (<90%)",
      "Respiratory Rate shifted +2.4 vs 21d baseline (3.5 SD)",
      "Resting Heart Rate shifted +5.0 vs 21d baseline (2.8 SD)",
      "Sleep-window coverage verified (6.8h non-nap sleep); Open Wearables device wear time is unverified; no qualifying RPM day recorded.",
    ],
    baselines: {
      rhrMean: 62.0,
      rhrStd: 1.8,
      hrvMean: 38.0,
      hrvStd: 3.8,
      respMean: 16.2,
      respStd: 0.5,
      spo2Mean: 95.8,
    },
    todayMetrics: {
      rhr: 67.0,
      hrv: 34.2,
      resp: 18.6,
      spo2: 88.4,
      tempDelta: 0.28,
      sleepMins: 408,
      wearHours: 0,
    },
    todayCheckIn: {
      received: true,
      loggedAtLabel: "06:42 AM EST",
      energy: 2,
      soreness: 2,
      stress: 3,
      symptoms: ["Fatigue", "Nasal Congestion"],
      lifestyle: [],
      note: "Woke up twice feeling short of breath with heavy nasal congestion.",
    },
    soapSummary: {
      subjective:
        "Patient logged morning check-in at 06:42 AM reporting Energy 2/5, Fatigue, and Nasal Congestion: \"Woke up twice feeling short of breath with heavy nasal congestion.\" No alcohol or late exertion reported.",
      objective:
        "Priority Score 90/100 (ACTION_REQUIRED). Overnight mean SpO2 fell to 88.4% vs 95.8% 21d baseline (<90% acute guardrail). Respiratory rate rose to 18.6 brpm (21d baseline 16.2 ± 0.5 brpm). RHR rose to 67.0 bpm (21d baseline 62.0 ± 1.8 bpm); HRV 34.2 ms (21d baseline 38.0 ± 3.8 ms).",
      clinicalPrompts: [
        "Confirm awake resting pulse-oximetry reading and evaluate acute dyspnea or orthopnea.",
        "Review CPAP / positional sleep adherence and determine if same-day pulmonary/clinic evaluation is indicated.",
      ],
    },
    executiveBullets: [
      "Acute SpO2 Guardrail (90/100): Overnight SpO2 dropped to 88.4% (21d mean 95.8%) alongside Resp Rate 18.6 vs 16.2 brpm.",
      "Patient Context: Reported Fatigue + Nasal Congestion at 06:42 AM with restless breathing overnight.",
      "Outreach & Billing: Pending urgent clinician call; consumer Oura source carries 0 RPM device-supply days (0 call mins this month).",
    ],
    series21d: build21DaySeries({
      rhrBase: 62.0,
      hrvBase: 38.0,
      respBase: 16.2,
      spo2Base: 95.8,
      wearVerified: false,
      driftType: "acute_spo2",
    }),
    spotMeasurements: [
      {
        id: "spot_elena_bp_1",
        kind: "blood_pressure",
        measuredAt: "2026-12-01T07:05:00-05:00",
        receivedAt: "2026-12-01T12:05:14Z",
        systolic: 136,
        diastolic: 86,
        unit: "mmHg",
        quality: "position: sitting",
        provider: "withings",
        deviceModel: "BPM Connect",
        deviceKey: "9f42c108e7a11b04",
        origin: "open_wearables",
      },
    ],
    outreachHistory: [],
    monitoringPlan: {
      revision: 2,
      ownerId: "dr_patel_01",
      ownerName: "Dr. Arjun Patel, MD",
      authorId: "dr_patel_01",
      authorName: "Dr. Arjun Patel, MD",
      cadence: "daily",
      metrics: ["oxygen_saturation", "respiratory_rate", "resting_hr", "sleep"],
      effectiveDate: "2026-11-18",
    },
    deviceSources: [
      {
        provider: "ow:oura",
        displayName: "Oura Ring Gen 4",
        lane: "cloud_oauth",
        status: "connected",
        latestDay: "2026-12-01",
        receivedAtUtc: "2026-12-01T11:38:00Z",
        providerSyncedAtUtc: "2026-12-01T11:36:12Z",
        checkedAtUtc: "2026-12-01T11:55:00Z",
        wearTimeVerified: false,
      },
    ],
    rpmTracker: {
      fdaClearedDevice: false,
      transmittedDays30d: 0,
      deviceSupplyCode: null,
      interactiveMinutesMonth: 0,
      careMgmtCode: null,
      minutesNeededFor99457: 20,
    },
    appointment: {
      appointmentId: "appt_dec01_03",
      scheduledTimeLabel: "11:30 AM",
      scheduledStartIso: "2026-12-01T11:30:00-05:00",
      durationMins: 30,
      visitType: "Same-Day Add-On · Respiratory & Apnea Review",
      fhirStatus: "booked",
      room: "Telehealth / Exam 4",
      clinicianId: "dr_patel_01",
      clinicianName: "Dr. Arjun Patel, MD",
      reasonForVisit: "Overnight SpO2 desaturation (<90%) + nasal congestion check.",
    },
  },
  {
    patientId: "pat_01_drift",
    fullName: "Marcus Vance",
    age: 46,
    phoneE164: "+18565550101",
    assignedClinicianId: "dr_patel_01",
    assignedClinicianName: "Dr. Arjun Patel, MD",
    tags: ["Winslow 5K Cohort", "Hypertension History"],
    primaryProvider: "winslow_band_v1",
    primaryDeviceLabel: "Winslow Recovery Band v1",
    tier: "ACTION_REQUIRED",
    priorityScore: 86,
    streakDays: 3,
    callStatus: "PENDING_OUTREACH",
    headlineSummary: "Sustained physiological drift for 3 consecutive days",
    triggeredReasons: [
      "Sustained physiological drift for 3 consecutive days",
      "Concordant autonomic suppression + elevated respiratory/thermal marker",
      "Overnight HRV shifted -17.6 vs 21d baseline (3.5 SD)",
      "Resting Heart Rate shifted +10.5 vs 21d baseline (3.5 SD)",
      "Skin Temperature shifted +0.9 vs 21d baseline (3.5 SD)",
    ],
    baselines: {
      rhrMean: 58.0,
      rhrStd: 1.6,
      hrvMean: 44.0,
      hrvStd: 4.2,
      respMean: 15.6,
      respStd: 0.45,
      spo2Mean: 96.8,
    },
    todayMetrics: {
      rhr: 68.5,
      hrv: 26.4,
      resp: 18.4,
      spo2: 95.2,
      tempDelta: 0.89,
      sleepMins: 375,
      wearHours: 22.8,
    },
    todayCheckIn: {
      received: true,
      loggedAtLabel: "06:58 AM EST",
      energy: 2,
      soreness: 3,
      stress: 4,
      symptoms: ["Chills", "Sore Throat"],
      lifestyle: [],
      note: "Woke up sweating with a scratchy throat 3 days after the Winslow 5K; no alcohol.",
    },
    soapSummary: {
      subjective:
        "46yo male (Hypertension History, Winslow 5K runner) logged Chills + Sore Throat at 06:58 AM (Energy 2/5, Stress 4/5): \"Woke up sweating with a scratchy throat 3 days after the Winslow 5K; no alcohol.\"",
      objective:
        "Priority Score 86/100 (ACTION_REQUIRED, Day 3 consecutive multi-signal drift). RHR 68.5 bpm vs 58.0 ± 1.6 bpm 21d mean (+10.5 bpm); HRV 26.4 ms vs 44.0 ± 4.2 ms (-40%); Resp Rate 18.4 brpm vs 15.6 ± 0.45 brpm; Skin Temp +0.89 C. Morning spot cuff: 122/80 mmHg (motion flagged); Weight 159.5 lb (72.6 kg on Nov 30).",
      clinicalPrompts: [
        "Assess febrile/upper-respiratory symptom progression vs post-5K autonomic strain and advise rest from training.",
        "Re-check seated resting blood pressure without arm movement (today's 122/80 mmHg flagged cuff motion).",
      ],
    },
    executiveBullets: [
      "3-Day Concordant Drift (86/100): RHR +10.5 bpm (68.5 vs 58.0), HRV -40% (26.4 vs 44.0 ms), Resp 18.4 brpm, Skin Temp +0.89 C.",
      "Patient Check-In & Spot Vitals: Chills + Sore Throat (no alcohol); morning cuff 122/80 mmHg (motion flagged) & 159.5 lb.",
      "RPM Threshold Near: 25 verified wear days (CPT 99454 eligible) & 12 interactive mins logged — 8 mins away from CPT 99457.",
    ],
    series21d: build21DaySeries({
      rhrBase: 58.0,
      hrvBase: 44.0,
      respBase: 15.6,
      spo2Base: 96.8,
      wearVerified: true,
      driftType: "3d_viral",
    }),
    spotMeasurements: [
      {
        id: "spot_marcus_bp_dec1",
        kind: "blood_pressure",
        measuredAt: "2026-12-01T07:18:00-05:00",
        receivedAt: "2026-12-01T12:18:09Z",
        systolic: 122,
        diastolic: 80,
        unit: "mmHg",
        quality: "motion flagged",
        provider: "winslow_ble_cuff",
        deviceModel: "Winslow Cuff Pro 0x1810",
        deviceKey: "a8104f9c2201d4b7",
        origin: "companion",
      },
      {
        id: "spot_marcus_wt_dec1",
        kind: "weight",
        measuredAt: "2026-12-01T07:20:00-05:00",
        receivedAt: "2026-12-01T12:20:22Z",
        weight: 159.5,
        unit: "lb",
        quality: null,
        provider: "withings",
        deviceModel: "Body Comp Scale",
        deviceKey: "77c091e23b8f0041",
        origin: "direct",
      },
      {
        id: "spot_marcus_wt_nov30",
        kind: "weight",
        measuredAt: "2026-11-30T07:32:00-05:00",
        receivedAt: "2026-11-30T12:33:05Z",
        weight: 72.6,
        unit: "kg",
        quality: null,
        provider: "withings",
        deviceModel: "Body Comp Scale",
        deviceKey: "77c091e23b8f0041",
        origin: "open_wearables",
      },
    ],
    outreachHistory: [
      {
        id: "att_marcus_1",
        attemptedAtUtc: "2026-12-01T12:25:00Z",
        clinicianName: "RN Maya Lin",
        outcome: "VOICEMAIL",
        nextStep: "I-PASS Handoff: Left callback request before 10:15 AM in-clinic visit; confirm oral temp & repeat seated BP.",
      },
    ],
    monitoringPlan: {
      revision: 3,
      ownerId: "dr_patel_01",
      ownerName: "Dr. Arjun Patel, MD",
      authorId: "dr_chen_02",
      authorName: "Dr. Sarah Chen, DO",
      cadence: "daily",
      metrics: ["resting_hr", "hrv", "respiratory_rate", "sleep", "steps"],
      effectiveDate: "2026-11-29",
    },
    deviceSources: [
      {
        provider: "winslow_band_v1",
        displayName: "Winslow Recovery Band v1",
        lane: "ble_native",
        status: "connected",
        latestDay: "2026-12-01",
        receivedAtUtc: "2026-12-01T11:50:10Z",
        providerSyncedAtUtc: "2026-12-01T11:50:08Z",
        checkedAtUtc: "2026-12-01T12:00:00Z",
        wearTimeVerified: true,
      },
      {
        provider: "ow:withings",
        displayName: "Withings Body Scale",
        lane: "cloud_oauth",
        status: "connected",
        latestDay: "2026-12-01",
        receivedAtUtc: "2026-12-01T12:20:22Z",
        providerSyncedAtUtc: "2026-12-01T12:19:50Z",
        checkedAtUtc: "2026-12-01T12:20:22Z",
        wearTimeVerified: false,
      },
    ],
    rpmTracker: {
      fdaClearedDevice: true,
      transmittedDays30d: 25,
      deviceSupplyCode: "CPT_99454",
      interactiveMinutesMonth: 12,
      careMgmtCode: "CPT_99470",
      minutesNeededFor99457: 8,
    },
    appointment: {
      appointmentId: "appt_dec01_02",
      scheduledTimeLabel: "10:15 AM",
      scheduledStartIso: "2026-12-01T10:15:00-05:00",
      durationMins: 25,
      visitType: "Post-Race Hypertension & Recovery Check",
      fhirStatus: "checked-in",
      room: "Exam Room 2",
      clinicianId: "dr_patel_01",
      clinicianName: "Dr. Arjun Patel, MD",
      reasonForVisit: "3-day post-5K autonomic drift + hypertension medication & cuff review.",
    },
  },
  {
    patientId: "pat_03_buffer",
    fullName: "Devon Brooks",
    age: 29,
    phoneE164: "+18565550103",
    assignedClinicianId: "dr_chen_02",
    assignedClinicianName: "Dr. Sarah Chen, DO",
    tags: ["Winslow 5K Cohort", "Sub-18 5K Pace"],
    primaryProvider: "ow:whoop",
    primaryDeviceLabel: "WHOOP 4.0",
    tier: "WATCH_LIST",
    priorityScore: 68,
    streakDays: 1,
    callStatus: "PENDING_OUTREACH",
    headlineSummary: "Day-1 post-exertion recovery buffer applied",
    triggeredReasons: [
      "Day-1 post-exertion recovery buffer applied",
      "Resting Heart Rate shifted +7.5 vs 21d baseline (3.5 SD)",
      "Overnight HRV shifted -22.0 vs 21d baseline (3.5 SD)",
      "Sleep-window coverage verified (7.2h non-nap sleep); Open Wearables device wear time is unverified; no qualifying RPM day recorded.",
    ],
    baselines: {
      rhrMean: 49.0,
      rhrStd: 1.4,
      hrvMean: 78.0,
      hrvStd: 6.0,
      respMean: 14.4,
      respStd: 0.4,
      spo2Mean: 97.6,
    },
    todayMetrics: {
      rhr: 56.5,
      hrv: 56.0,
      resp: 15.8,
      spo2: 97.4,
      tempDelta: 0.45,
      sleepMins: 432,
      wearHours: 0,
    },
    todayCheckIn: {
      received: true,
      loggedAtLabel: "07:10 AM EST",
      energy: 3,
      soreness: 4,
      stress: 2,
      symptoms: [],
      lifestyle: ["Hard Track Intervals"],
      note: "Heavy 12x400m track session last evening; legs sore but zero illness symptoms.",
    },
    soapSummary: {
      subjective:
        "29yo competitive runner logged Soreness 4/5 and Hard Track Intervals at 07:10 AM with zero infectious symptoms: \"Heavy 12x400m track session last evening; legs sore but zero illness symptoms.\"",
      objective:
        "Priority Score 68/100 (WATCH_LIST — auto-downgraded from 78 via Day-1 post-exertion recovery buffer after yesterday's 18.9 strain). RHR 56.5 vs 49.0 bpm; HRV 56.0 vs 78.0 ms; SpO2 97.4%.",
      clinicalPrompts: [
        "Monitor tomorrow's morning digest passively; escalate only if autonomic suppression persists to Day 2–3 on rest.",
      ],
    },
    executiveBullets: [
      "Exertion Buffer Applied (68/100 Watch List): Day-1 RHR +7.5 bpm & HRV -22 ms explained by 18.9 strain track workout.",
      "Patient Check-In: Logged Soreness 4/5 + Hard Track Intervals; explicitly no fever, chills, or respiratory symptoms.",
      "Recommended Action: Hold phone outreach today unless drift extends into a Day-2 streak tomorrow.",
    ],
    series21d: build21DaySeries({
      rhrBase: 49.0,
      hrvBase: 78.0,
      respBase: 14.4,
      spo2Base: 97.6,
      wearVerified: false,
      driftType: "post_race_buffer",
    }),
    spotMeasurements: [],
    outreachHistory: [],
    monitoringPlan: {
      revision: 1,
      ownerId: "dr_chen_02",
      ownerName: "Dr. Sarah Chen, DO",
      authorId: "dr_chen_02",
      authorName: "Dr. Sarah Chen, DO",
      cadence: "weekly",
      metrics: ["resting_hr", "hrv", "respiratory_rate"],
      effectiveDate: "2026-11-10",
    },
    deviceSources: [
      {
        provider: "ow:whoop",
        displayName: "WHOOP 4.0",
        lane: "cloud_oauth",
        status: "connected",
        latestDay: "2026-12-01",
        receivedAtUtc: "2026-12-01T11:42:00Z",
        providerSyncedAtUtc: "2026-12-01T11:40:00Z",
        checkedAtUtc: "2026-12-01T12:00:00Z",
        wearTimeVerified: false,
      },
    ],
    rpmTracker: {
      fdaClearedDevice: false,
      transmittedDays30d: 0,
      deviceSupplyCode: null,
      interactiveMinutesMonth: 0,
      careMgmtCode: null,
      minutesNeededFor99457: 20,
    },
  },
  {
    patientId: "pat_04_watch",
    fullName: "Priya Nair",
    age: 37,
    phoneE164: "+18565550104",
    assignedClinicianId: "dr_chen_02",
    assignedClinicianName: "Dr. Sarah Chen, DO",
    tags: ["Winslow 5K Cohort", "Masters Runner"],
    primaryProvider: "ow:garmin",
    primaryDeviceLabel: "Garmin Forerunner 265",
    tier: "WATCH_LIST",
    priorityScore: 52,
    streakDays: 2,
    callStatus: "PENDING_OUTREACH",
    headlineSummary: "Resting Heart Rate shifted +3.8 vs 21d baseline (2.5 SD)",
    triggeredReasons: [
      "Resting Heart Rate shifted +3.8 vs 21d baseline (2.5 SD)",
      "Overnight HRV shifted -10.5 vs 21d baseline (2.3 SD)",
      "Sleep-window coverage verified (5.9h non-nap sleep); Open Wearables device wear time is unverified; no qualifying RPM day recorded.",
    ],
    baselines: {
      rhrMean: 55.0,
      rhrStd: 1.5,
      hrvMean: 54.0,
      hrvStd: 4.5,
      respMean: 15.2,
      respStd: 0.45,
      spo2Mean: 97.0,
    },
    todayMetrics: {
      rhr: 58.8,
      hrv: 43.5,
      resp: 15.5,
      spo2: 96.9,
      tempDelta: 0.14,
      sleepMins: 355,
      wearHours: 0,
    },
    todayCheckIn: {
      received: true,
      loggedAtLabel: "07:31 AM EST",
      energy: 3,
      soreness: 2,
      stress: 4,
      symptoms: [],
      lifestyle: ["Late Meal", "Alcohol (2 glasses)"],
      note: "Client dinner ran late with two glasses of wine; slept lightly.",
    },
    soapSummary: {
      subjective:
        "37yo female logged Stress 4/5, Late Meal, and Alcohol (2 glasses) at 07:31 AM with zero infectious symptoms.",
      objective:
        "Priority Score 52/100 (WATCH_LIST, 2d mild autonomic shift). RHR 58.8 vs 55.0 bpm; HRV 43.5 vs 54.0 ms; Resp Rate unchanged at 15.5 vs 15.2 brpm; SpO2 96.9%.",
      clinicalPrompts: [
        "Mild RHR/HRV shift aligns with reported evening alcohol and late meal while respiratory rate remains flat.",
      ],
    },
    executiveBullets: [
      "Mild Autonomic Shift (52/100 Watch List): RHR +3.8 bpm & HRV -10.5 ms with completely stable respiratory rate (15.5 brpm).",
      "Subjective Explanation: Patient logged Late Meal + Alcohol (2 glasses) and work stress; no symptoms.",
      "Action: Keep on passive watch list; scheduled for 1:45 PM sports-nutrition check-in today.",
    ],
    series21d: build21DaySeries({
      rhrBase: 55.0,
      hrvBase: 54.0,
      respBase: 15.2,
      spo2Base: 97.0,
      wearVerified: false,
      driftType: "watch_alcohol",
    }),
    spotMeasurements: [],
    outreachHistory: [],
    monitoringPlan: {
      revision: 1,
      ownerId: "dr_chen_02",
      ownerName: "Dr. Sarah Chen, DO",
      authorId: "dr_chen_02",
      authorName: "Dr. Sarah Chen, DO",
      cadence: "weekly",
      metrics: ["resting_hr", "hrv"],
      effectiveDate: "2026-11-12",
    },
    deviceSources: [
      {
        provider: "ow:garmin",
        displayName: "Garmin Forerunner 265",
        lane: "cloud_oauth",
        status: "connected",
        latestDay: "2026-12-01",
        receivedAtUtc: "2026-12-01T11:20:00Z",
        providerSyncedAtUtc: "2026-12-01T11:19:12Z",
        checkedAtUtc: "2026-12-01T11:55:00Z",
        wearTimeVerified: false,
      },
    ],
    rpmTracker: {
      fdaClearedDevice: false,
      transmittedDays30d: 0,
      deviceSupplyCode: null,
      interactiveMinutesMonth: 5,
      careMgmtCode: null,
      minutesNeededFor99457: 15,
    },
    appointment: {
      appointmentId: "appt_dec01_04",
      scheduledTimeLabel: "01:45 PM",
      scheduledStartIso: "2026-12-01T13:45:00-05:00",
      durationMins: 20,
      visitType: "Sports Medicine & Recovery Consult",
      fhirStatus: "booked",
      room: "Exam Room 1",
      clinicianId: "dr_chen_02",
      clinicianName: "Dr. Sarah Chen, DO",
      reasonForVisit: "Post-5K training block planning & sleep recovery review.",
    },
  },
  {
    patientId: "pat_06_stable",
    fullName: "Hannah Kim",
    age: 33,
    phoneE164: "+18565550106",
    assignedClinicianId: "dr_patel_01",
    assignedClinicianName: "Dr. Arjun Patel, MD",
    tags: ["Winslow 5K Cohort", "Preventive Care"],
    primaryProvider: "winslow_band_v1",
    primaryDeviceLabel: "Winslow Recovery Band v1",
    tier: "STABLE",
    priorityScore: 11,
    streakDays: 0,
    callStatus: "COMPLETED",
    headlineSummary: "Within personal 21-day baseline.",
    triggeredReasons: ["Within personal 21-day baseline."],
    baselines: {
      rhrMean: 51.0,
      rhrStd: 0.8,
      hrvMean: 66.0,
      hrvStd: 2.4,
      respMean: 14.8,
      respStd: 0.3,
      spo2Mean: 97.5,
    },
    todayMetrics: {
      rhr: 51.2,
      hrv: 65.5,
      resp: 14.8,
      spo2: 97.5,
      tempDelta: 0.02,
      sleepMins: 452,
      wearHours: 23.1,
    },
    todayCheckIn: {
      received: true,
      loggedAtLabel: "07:04 AM EST",
      energy: 5,
      soreness: 1,
      stress: 1,
      symptoms: [],
      lifestyle: ["Morning Mobility"],
      note: "Feeling rested and completely recovered from Saturday's 5K.",
    },
    soapSummary: {
      subjective:
        "33yo female here for 09:00 AM Preventive Follow-Up. Morning check-in Energy 5/5, Soreness 1/5, Stress 1/5: \"Feeling rested and completely recovered from Saturday's 5K.\"",
      objective:
        "Priority Score 11/100 (STABLE — 25/25 days synced). RHR 51.2 vs 51.0 bpm 21d mean; HRV 65.5 vs 66.0 ms; Resp Rate 14.8 brpm; SpO2 97.5%. Morning home BP: 116/74 mmHg (quality: ok).",
      clinicalPrompts: [
        "Share 21-day recovery curve on exam-room screen to reinforce post-race sleep consistency.",
        "Both CPT 99454 (25 tx days) and CPT 99457 (22 call mins) thresholds satisfied for the billing period.",
      ],
    },
    executiveBullets: [
      "Stable 21-Day Baseline (11/100): RHR 51.2 bpm & HRV 65.5 ms tracking tightly inside personal band; home BP 116/74 mmHg.",
      "Today's 09:00 AM Visit: Patient arrived in Exam Room 1; ideal candidate for Exam-Room Visit Share.",
      "RPM Complete: CPT 99454 (25 tx days) + CPT 99457 (22 interactive mins) fully met.",
    ],
    series21d: build21DaySeries({
      rhrBase: 51.0,
      hrvBase: 66.0,
      respBase: 14.8,
      spo2Base: 97.5,
      wearVerified: true,
      driftType: "stable",
    }),
    spotMeasurements: [
      {
        id: "spot_hannah_bp_1",
        kind: "blood_pressure",
        measuredAt: "2026-12-01T07:00:00-05:00",
        receivedAt: "2026-12-01T12:00:19Z",
        systolic: 116,
        diastolic: 74,
        unit: "mmHg",
        quality: "ok",
        provider: "apple_health",
        deviceModel: "Omron Evolv",
        deviceKey: "33b910c4a1209f11",
        origin: "companion",
      },
    ],
    outreachHistory: [
      {
        id: "att_hannah_1",
        attemptedAtUtc: "2026-11-24T14:45:00Z",
        clinicianName: "Dr. Arjun Patel, MD",
        outcome: "REACHED_PATIENT",
        durationSeconds: 1320,
        nextStep: "Monthly wellness & race-week hydration review completed.",
      },
    ],
    monitoringPlan: {
      revision: 1,
      ownerId: "dr_patel_01",
      ownerName: "Dr. Arjun Patel, MD",
      authorId: "dr_patel_01",
      authorName: "Dr. Arjun Patel, MD",
      cadence: "weekly",
      metrics: ["resting_hr", "hrv", "sleep"],
      effectiveDate: "2026-11-05",
    },
    deviceSources: [
      {
        provider: "winslow_band_v1",
        displayName: "Winslow Recovery Band v1",
        lane: "ble_native",
        status: "connected",
        latestDay: "2026-12-01",
        receivedAtUtc: "2026-12-01T11:48:00Z",
        providerSyncedAtUtc: "2026-12-01T11:47:55Z",
        checkedAtUtc: "2026-12-01T12:00:00Z",
        wearTimeVerified: true,
      },
    ],
    rpmTracker: {
      fdaClearedDevice: true,
      transmittedDays30d: 25,
      deviceSupplyCode: "CPT_99454",
      interactiveMinutesMonth: 22,
      careMgmtCode: "CPT_99457",
      minutesNeededFor99457: 0,
    },
    appointment: {
      appointmentId: "appt_dec01_01",
      scheduledTimeLabel: "09:00 AM",
      scheduledStartIso: "2026-12-01T09:00:00-05:00",
      durationMins: 20,
      visitType: "Annual Preventive & Longevity Follow-Up",
      fhirStatus: "arrived",
      room: "Exam Room 1",
      clinicianId: "dr_patel_01",
      clinicianName: "Dr. Arjun Patel, MD",
      reasonForVisit: "Review 30-day wearable baseline, home blood pressure log, and winter training plan.",
    },
  },
  {
    patientId: "pat_05_flare",
    fullName: "Thomas Gallagher",
    age: 42,
    phoneE164: "+18565550105",
    assignedClinicianId: "dr_patel_01",
    assignedClinicianName: "Dr. Arjun Patel, MD",
    tags: ["Winslow 5K Cohort", "Prior Nov Viral Flare"],
    primaryProvider: "winslow_band_v1",
    primaryDeviceLabel: "Winslow Recovery Band v1",
    tier: "STABLE",
    priorityScore: 18,
    streakDays: 0,
    callStatus: "NONE",
    headlineSummary: "Within personal 21-day baseline.",
    triggeredReasons: ["Within personal 21-day baseline."],
    baselines: {
      rhrMean: 57.0,
      rhrStd: 1.5,
      hrvMean: 49.0,
      hrvStd: 4.0,
      respMean: 15.5,
      respStd: 0.4,
      spo2Mean: 96.5,
    },
    todayMetrics: {
      rhr: 57.4,
      hrv: 48.2,
      resp: 15.5,
      spo2: 96.6,
      tempDelta: 0.04,
      sleepMins: 438,
      wearHours: 22.1,
    },
    todayCheckIn: {
      received: true,
      loggedAtLabel: "07:19 AM EST",
      energy: 4,
      soreness: 2,
      stress: 2,
      symptoms: [],
      lifestyle: [],
      note: "Steady recovery week.",
    },
    soapSummary: {
      subjective: "42yo male reports Energy 4/5 and no symptoms.",
      objective: "Priority Score 18/100 (STABLE). RHR 57.4 vs 57.0 bpm; HRV 48.2 vs 49.0 ms; Resp 15.5 brpm.",
      clinicalPrompts: [
        "15 interactive RPM minutes accrued this month — 5-minute check-in call before month-end completes CPT 99457.",
      ],
    },
    executiveBullets: [
      "Stable Baseline (18/100): Prior Nov 15–17 viral flare excluded from 21d baseline; fully normalized today.",
      "Patient Check-In: Energy 4/5, no symptoms.",
      "RPM Opportunity: 25 tx days (CPT 99454 met) + 15 call mins (CPT 99470 met; 5 mins from CPT 99457).",
    ],
    series21d: build21DaySeries({
      rhrBase: 57.0,
      hrvBase: 49.0,
      respBase: 15.5,
      spo2Base: 96.5,
      wearVerified: true,
      driftType: "stable",
    }),
    spotMeasurements: [],
    outreachHistory: [],
    monitoringPlan: {
      revision: 1,
      ownerId: "dr_patel_01",
      ownerName: "Dr. Arjun Patel, MD",
      authorId: "dr_patel_01",
      authorName: "Dr. Arjun Patel, MD",
      cadence: "weekly",
      metrics: ["resting_hr", "hrv", "respiratory_rate"],
      effectiveDate: "2026-11-08",
    },
    deviceSources: [
      {
        provider: "winslow_band_v1",
        displayName: "Winslow Recovery Band v1",
        lane: "ble_native",
        status: "connected",
        latestDay: "2026-12-01",
        receivedAtUtc: "2026-12-01T11:30:00Z",
        providerSyncedAtUtc: "2026-12-01T11:29:50Z",
        checkedAtUtc: "2026-12-01T12:00:00Z",
        wearTimeVerified: true,
      },
    ],
    rpmTracker: {
      fdaClearedDevice: true,
      transmittedDays30d: 25,
      deviceSupplyCode: "CPT_99454",
      interactiveMinutesMonth: 15,
      careMgmtCode: "CPT_99470",
      minutesNeededFor99457: 5,
    },
  },
  {
    patientId: "pat_07_newbie",
    fullName: "Jordan Alvarez",
    age: 26,
    phoneE164: "+18565550107",
    assignedClinicianId: "dr_chen_02",
    assignedClinicianName: "Dr. Sarah Chen, DO",
    tags: ["Winslow 5K Cohort", "Late Registration"],
    primaryProvider: "health_connect",
    primaryDeviceLabel: "Amazfit Balance (Health Connect)",
    tier: "INSUFFICIENT_DATA",
    priorityScore: 0,
    streakDays: 0,
    callStatus: "NONE",
    headlineSummary: "Calibrating 21-day baseline (4/7 qualifying nights)",
    triggeredReasons: ["Insufficient calibration history (<7d) — Day 4 of 7 received"],
    baselines: {
      rhrMean: 60.0,
      rhrStd: 1.7,
      hrvMean: 52.0,
      hrvStd: 4.8,
      respMean: 15.9,
      respStd: 0.5,
      spo2Mean: 97.1,
    },
    todayMetrics: {
      rhr: 60.5,
      hrv: 51.0,
      resp: 16.0,
      spo2: 97.1,
      tempDelta: 0.0,
      sleepMins: 425,
      wearHours: 21.4,
    },
    todayCheckIn: {
      received: true,
      loggedAtLabel: "08:02 AM EST",
      energy: 4,
      soreness: 2,
      stress: 2,
      symptoms: [],
      lifestyle: [],
      note: "Day 4 wearing the watch overnight.",
    },
    soapSummary: {
      subjective: "26yo runner on Day 4 of onboarding calibration; Energy 4/5, asymptomatic.",
      objective: "4 of 7 required baseline nights collected (RHR 60.5 bpm, HRV 51.0 ms, SpO2 97.1%). Acute guardrails active and clear.",
      clinicalPrompts: ["Automated drift Z-scoring unlocks after 3 additional overnight syncs."],
    },
    executiveBullets: [
      "Calibration Window (4/7 Nights): Acute thresholds active & normal (SpO2 97.1%, RHR 60.5 bpm).",
      "Device Source: Android Health Connect Companion bridge syncing on schedule.",
      "No clinician action needed.",
    ],
    series21d: build21DaySeries({
      rhrBase: 60.0,
      hrvBase: 52.0,
      respBase: 15.9,
      spo2Base: 97.1,
      wearVerified: true,
      driftType: "short_cal",
    }),
    spotMeasurements: [],
    outreachHistory: [],
    monitoringPlan: {
      revision: 1,
      ownerId: "dr_chen_02",
      ownerName: "Dr. Sarah Chen, DO",
      authorId: "dr_chen_02",
      authorName: "Dr. Sarah Chen, DO",
      cadence: "weekly",
      metrics: ["resting_hr", "hrv"],
      effectiveDate: "2026-11-28",
    },
    deviceSources: [
      {
        provider: "health_connect",
        displayName: "Amazfit via Health Connect",
        lane: "mobile_hub",
        status: "connected",
        latestDay: "2026-12-01",
        receivedAtUtc: "2026-12-01T12:12:00Z",
        providerSyncedAtUtc: "2026-12-01T12:10:00Z",
        checkedAtUtc: "2026-12-01T12:12:00Z",
        wearTimeVerified: true,
      },
    ],
    rpmTracker: {
      fdaClearedDevice: false,
      transmittedDays30d: 4,
      deviceSupplyCode: null,
      interactiveMinutesMonth: 0,
      careMgmtCode: null,
      minutesNeededFor99457: 20,
    },
  },
  {
    patientId: "pat_08_nosync",
    fullName: "Claire Bennett",
    age: 49,
    phoneE164: "+18565550108",
    assignedClinicianId: "dr_patel_01",
    assignedClinicianName: "Dr. Arjun Patel, MD",
    tags: ["Winslow 5K Cohort"],
    primaryProvider: "ow:oura",
    primaryDeviceLabel: "Oura Ring Gen 3",
    tier: "MISSING_SYNC",
    priorityScore: 0,
    streakDays: 0,
    callStatus: "NONE",
    headlineSummary: "Reading delayed — no overnight summary received for 2026-12-01",
    triggeredReasons: ["Provider token valid; latest measurement dated 2026-11-30."],
    baselines: {
      rhrMean: 59.0,
      rhrStd: 1.6,
      hrvMean: 41.0,
      hrvStd: 3.9,
      respMean: 16.0,
      respStd: 0.45,
      spo2Mean: 96.4,
    },
    todayMetrics: {
      rhr: null,
      hrv: null,
      resp: null,
      spo2: null,
      tempDelta: null,
      sleepMins: null,
      wearHours: null,
    },
    todayCheckIn: {
      received: false,
      loggedAtLabel: null,
      energy: null,
      soreness: null,
      stress: null,
      symptoms: [],
      lifestyle: [],
      note: null,
    },
    soapSummary: {
      subjective: "No daily check-in submitted yet for 2026-12-01.",
      objective: "No wearable summary received for 2026-12-01. OAuth grant verified active at 06:30 AM; ring likely awaiting Bluetooth sync to phone.",
      clinicalPrompts: ["Catch-up pipeline at 08:30 AM will re-poll Open Wearables automatically."],
    },
    executiveBullets: [
      "Missing Sync Today: Oura OAuth connection verified active, but ring has not uploaded Dec 1 sleep yet.",
      "Prior 24-Day History: Stable baseline (RHR 59.0 bpm, HRV 41.0 ms).",
      "Automated 08:30 AM catch-up pass queued.",
    ],
    series21d: build21DaySeries({
      rhrBase: 59.0,
      hrvBase: 41.0,
      respBase: 16.0,
      spo2Base: 96.4,
      wearVerified: false,
      driftType: "missing_today",
    }),
    spotMeasurements: [],
    outreachHistory: [],
    monitoringPlan: {
      revision: 1,
      ownerId: "dr_patel_01",
      ownerName: "Dr. Arjun Patel, MD",
      authorId: "dr_patel_01",
      authorName: "Dr. Arjun Patel, MD",
      cadence: "weekly",
      metrics: ["resting_hr", "hrv", "oxygen_saturation"],
      effectiveDate: "2026-11-07",
    },
    deviceSources: [
      {
        provider: "ow:oura",
        displayName: "Oura Ring Gen 3",
        lane: "cloud_oauth",
        status: "reading_delayed",
        latestDay: "2026-11-30",
        receivedAtUtc: "2026-11-30T11:44:00Z",
        providerSyncedAtUtc: "2026-11-30T11:42:10Z",
        checkedAtUtc: "2026-12-01T11:30:00Z",
        wearTimeVerified: false,
      },
    ],
    rpmTracker: {
      fdaClearedDevice: false,
      transmittedDays30d: 0,
      deviceSupplyCode: null,
      interactiveMinutesMonth: 8,
      careMgmtCode: null,
      minutesNeededFor99457: 12,
    },
  },
];
