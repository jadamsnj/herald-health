"use client";

import React, { useState } from "react";
import { Check, ClipboardCheck, Copy, Sparkles } from "lucide-react";
import { PatientRecord, SummaryStyle } from "@/lib/types";
import { requestBedrockSummary } from "@/lib/api";

interface ClinicalBriefCardProps {
  patient: PatientRecord;
  reportDate: string;
  onActionRecorded?: (actionName: string) => void;
}

export function ClinicalBriefCard({
  patient,
  reportDate,
  onActionRecorded,
}: ClinicalBriefCardProps) {
  const [style, setStyle] = useState<SummaryStyle>("soap");
  const [copied, setCopied] = useState(false);
  const [liveAiText, setLiveAiText] = useState<string | null>(null);
  const [loadingAi, setLoadingAi] = useState(false);

  const formattedPlainText =
    liveAiText ||
    (style === "soap"
      ? `HERALD HEALTH CLINICAL BRIEF (${reportDate})
Patient: ${patient.fullName} (${patient.age}y)
Subjective: ${patient.soapSummary.subjective}
Objective: ${patient.soapSummary.objective}
Review Prompts:
- ${patient.soapSummary.clinicalPrompts.join("\n- ")}`
      : `HERALD HEALTH 15s BRIEF (${reportDate}) — ${patient.fullName}
• ${patient.executiveBullets.join("\n• ")}`);

  async function handleCopy() {
    await navigator.clipboard.writeText(formattedPlainText);
    setCopied(true);
    onActionRecorded?.("copy_ehr_snippet");
    setTimeout(() => setCopied(false), 2000);
  }

  async function handleRefreshBedrock() {
    setLoadingAi(true);
    const md = await requestBedrockSummary(patient.patientId, reportDate, style);
    if (md) {
      setLiveAiText(md);
    }
    setLoadingAi(false);
    onActionRecorded?.("refresh_bedrock_summary");
  }

  return (
    <section className="rounded-xl border border-silver-200 bg-surface p-4 shadow-clinical">
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-silver-200 pb-3">
        <div>
          <div className="flex items-center gap-2">
            <h3 className="text-sm font-semibold text-slate-900">
              Clinical Synthesis &amp; EHR-Ready Note
            </h3>
            <span className="rounded border border-silver-200 bg-canvas px-1.5 py-0.5 text-[10px] font-medium text-slate-600">
              Non-Diagnostic CDS · Cited 21d Math
            </span>
          </div>
          <p className="mt-0.5 text-xs text-slate-500">{patient.headlineSummary}</p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <div className="flex rounded-lg border border-silver-200 bg-canvas p-0.5 text-xs">
            <button
              type="button"
              onClick={() => {
                setStyle("soap");
                setLiveAiText(null);
              }}
              className={`rounded-md px-2.5 py-1 font-medium transition ${
                style === "soap"
                  ? "bg-surface text-sapphire-700 shadow-sm"
                  : "text-slate-600 hover:text-slate-900"
              }`}
            >
              EHR SOAP
            </button>
            <button
              type="button"
              onClick={() => {
                setStyle("bullets");
                setLiveAiText(null);
              }}
              className={`rounded-md px-2.5 py-1 font-medium transition ${
                style === "bullets"
                  ? "bg-surface text-sapphire-700 shadow-sm"
                  : "text-slate-600 hover:text-slate-900"
              }`}
            >
              15s Brief
            </button>
          </div>

          <button
            type="button"
            onClick={handleRefreshBedrock}
            disabled={loadingAi}
            className="inline-flex items-center gap-1 rounded-lg border border-silver-200 bg-surface px-2.5 py-1 text-xs font-medium text-slate-700 transition hover:bg-silver-100 disabled:opacity-50"
          >
            <Sparkles className="h-3.5 w-3.5 text-sapphire-600" />
            {loadingAi ? "Querying Bedrock..." : "Bedrock Sync"}
          </button>

          <button
            type="button"
            onClick={handleCopy}
            className="inline-flex items-center gap-1.5 rounded-lg bg-sapphire-700 px-3 py-1 text-xs font-semibold text-white shadow-sm transition hover:bg-sapphire-800"
          >
            {copied ? <Check className="h-3.5 w-3.5" /> : <Copy className="h-3.5 w-3.5" />}
            <span>{copied ? "Copied to Clipboard" : "Copy for EHR"}</span>
            <kbd className="rounded bg-sapphire-800 px-1 font-mono text-[10px] text-sapphire-100">
              C
            </kbd>
          </button>
        </div>
      </div>

      {/* Patient Subjective Check-In Strip */}
      <div className="mt-3 rounded-lg border border-silver-200 bg-canvas px-3 py-2.5">
        <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
          <span className="font-semibold text-slate-800">
            Patient Morning Check-In{" "}
            {patient.todayCheckIn.received && (
              <span className="font-mono font-normal text-slate-500">
                ({patient.todayCheckIn.loggedAtLabel})
              </span>
            )}
          </span>
          {patient.todayCheckIn.received ? (
            <div className="flex items-center gap-3 font-mono text-xs tabular-nums">
              <span>Energy {patient.todayCheckIn.energy}/5</span>
              <span>Soreness {patient.todayCheckIn.soreness}/5</span>
              <span>Stress {patient.todayCheckIn.stress}/5</span>
            </div>
          ) : (
            <span className="text-slate-500">No check-in submitted today</span>
          )}
        </div>

        {patient.todayCheckIn.received && (
          <div className="mt-2 flex flex-wrap items-center gap-1.5">
            {patient.todayCheckIn.symptoms.map((sym) => (
              <span
                key={sym}
                className="rounded-md border border-rose-200 bg-rose-50 px-2 py-0.5 text-[11px] font-medium text-rose-800"
              >
                Symptom: {sym}
              </span>
            ))}
            {patient.todayCheckIn.lifestyle.map((tag) => (
              <span
                key={tag}
                className="rounded-md border border-sapphire-200 bg-sapphire-50 px-2 py-0.5 text-[11px] font-medium text-sapphire-800"
              >
                Context: {tag}
              </span>
            ))}
            {patient.todayCheckIn.note && (
              <p className="mt-1 w-full text-xs italic text-slate-700">
                &ldquo;{patient.todayCheckIn.note}&rdquo;
              </p>
            )}
          </div>
        )}
      </div>

      {/* Body: Live Bedrock Markdown OR Structured Deterministic View */}
      {liveAiText ? (
        <pre className="mt-3 whitespace-pre-wrap rounded-lg border border-sapphire-100 bg-sapphire-50/40 p-3 font-sans text-xs leading-relaxed text-slate-800">
          {liveAiText}
        </pre>
      ) : style === "soap" ? (
        <div className="mt-3 space-y-2.5 text-xs leading-relaxed text-slate-700">
          <div>
            <span className="font-semibold text-slate-900">Subjective: </span>
            {patient.soapSummary.subjective}
          </div>
          <div>
            <span className="font-semibold text-slate-900">
              Objective (vs. 21d Baseline):{" "}
            </span>
            <span className="tabular-nums">{patient.soapSummary.objective}</span>
          </div>
          <div>
            <span className="font-semibold text-slate-900">Clinical Review Prompts:</span>
            <ul className="mt-1 list-disc space-y-1 pl-4 text-slate-700">
              {patient.soapSummary.clinicalPrompts.map((prompt) => (
                <li key={prompt}>{prompt}</li>
              ))}
            </ul>
          </div>
        </div>
      ) : (
        <ul className="mt-3 space-y-2 text-xs leading-relaxed text-slate-700">
          {patient.executiveBullets.map((b) => (
            <li key={b} className="flex items-start gap-2">
              <ClipboardCheck className="mt-0.5 h-3.5 w-3.5 shrink-0 text-sapphire-700" />
              <span className="tabular-nums">{b}</span>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
