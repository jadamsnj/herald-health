// Which metrics lead on the clinician chart and the patient portal, and the one-line reason each matters.
// Order = clinical priority for the primary-care blood pressure pathway. Keep in step with
// docs/preventive-metrics.md, which cites the evidence for each.
export const PREVENTIVE_METRIC_ORDER = [
  "systolic", "diastolic", "weight", "resting_hr", "hrv", "sleep_minutes", "steps", "spo2", "resp_rate", "skin_temp_delta",
];

const HELP: Record<string, string> = {
  systolic: "Home average is a better guide than a single office reading.",
  weight: "A quick gain can mean fluid build-up; steady loss lowers blood pressure.",
  resting_hr: "A rise over the personal baseline can come before illness or overtraining.",
  hrv: "A sustained drop below baseline signals stress, poor recovery or illness.",
  sleep_minutes: "Regular short sleep is linked to higher blood pressure.",
  steps: "Daily movement is one of the strongest predictors of long-term health.",
  spo2: "Low overnight oxygen can point to sleep apnea, a common cause of high BP.",
};

export function metricHelp(id: string) { return HELP[id] || null; }
