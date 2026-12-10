"use client";

import React, { useCallback, useEffect, useState } from "react";
import {
  AssessmentQuestion, connectDexcom, disconnectDexcom, fmtDay, getMyAssessment, getMyAssessments, getMyDexcom, getMyLabs,
  LabMarker, MyDexcom, submitMyAssessment,
} from "@/lib/herald";
import type { PortalText } from "@/lib/portalText";
import { Card, ErrorNote } from "@/components/ui/kit";

const big = "min-h-[56px] rounded-xl px-5 py-3 text-lg font-semibold";

/** Questionnaires, one question per screen, large type. Urgent safety instructions show the moment it's sent. */
export function Questionnaires({ T, onDone, onHome }: { T: PortalText; onDone: () => void; onHome: () => void }) {
  const [list, setList] = useState<{ id: string; name: string; minutes: number; questions: number }[] | null>(null);
  const [active, setActive] = useState<{ id: string; name: string; questions: AssessmentQuestion[] } | null>(null);
  const [step, setStep] = useState(0);
  const [answers, setAnswers] = useState<Record<string, unknown>>({});
  const [result, setResult] = useState<{ message: string; urgent_instructions: string[] } | null>(null);
  const [error, setError] = useState<string | null>(null);
  const load = useCallback(() => getMyAssessments().then((r) => setList(r.waiting)).catch((e) => setError((e as Error).message)), []);
  useEffect(() => { load(); }, [load]);

  if (result) {
    return (
      <div className="space-y-4">
        {result.urgent_instructions.map((u) => (
          <div key={u} role="alert" className="rounded-2xl border-2 border-rose-300 bg-rose-50 p-5 text-xl leading-relaxed text-rose-900">{u}</div>
        ))}
        <Card className="p-6"><p className="text-2xl font-semibold text-slate-900">{T.sent_thanks}</p><p className="mt-2 text-lg text-slate-700">{result.message}</p></Card>
        <button type="button" className={`${big} w-full bg-sapphire-700 text-white`} onClick={() => { setResult(null); onHome(); }}>{T.back_home}</button>
      </div>
    );
  }
  if (active) {
    const q = active.questions[step];
    const value = answers[q.id];
    const set = (v: unknown) => setAnswers({ ...answers, [q.id]: v });
    const answered = value !== undefined && value !== "" && !(Array.isArray(value) && value.length === 0);
    const last = step === active.questions.length - 1;
    return (
      <Card className="p-6 sm:p-8">
        <p className="text-base text-slate-500">{active.name} · {T.question_of} {step + 1} {T.of} {active.questions.length}</p>
        <div className="mt-2 h-2 rounded-full bg-silver-200"><div className="h-2 rounded-full bg-sapphire-700" style={{ width: `${((step + 1) / active.questions.length) * 100}%` }} /></div>
        {q.stem && <p className="mt-5 text-lg text-slate-600">{q.stem}</p>}
        <h2 className="mt-3 text-2xl font-semibold leading-snug text-slate-900">{q.text}</h2>
        <div className="mt-5 space-y-3">
          {q.type === "choice" && q.options?.map((o) => (
            <button key={String(o.value)} type="button" onClick={() => set(o.value)} aria-pressed={value === o.value}
              className={`${big} block w-full border-2 text-left ${value === o.value ? "border-sapphire-700 bg-sapphire-50 text-sapphire-900" : "border-silver-300 bg-surface text-slate-800"}`}>{o.label}</button>
          ))}
          {q.type === "multi" && <>
            <p className="text-base text-slate-500">{T.choose_all}</p>
            {q.options?.map((o) => {
              const chosen = Array.isArray(value) && value.includes(o.value);
              const isNone = String(o.value).toLowerCase().startsWith("none");
              return (
                <button key={String(o.value)} type="button" aria-pressed={chosen} onClick={() => {
                  const cur = Array.isArray(value) ? value : [];
                  set(isNone ? (chosen ? [] : [o.value]) : chosen ? cur.filter((v) => v !== o.value)
                    : [...cur.filter((v) => !String(v).toLowerCase().startsWith("none")), o.value]);
                }} className={`${big} block w-full border-2 text-left ${chosen ? "border-sapphire-700 bg-sapphire-50 text-sapphire-900" : "border-silver-300 bg-surface text-slate-800"}`}>
                  {chosen ? "✓ " : ""}{o.label}
                </button>
              );
            })}
          </>}
          {(q.type === "number" || q.type === "scale") && (
            <input type="number" inputMode="numeric" min={q.min} max={q.max} value={value === undefined ? "" : String(value)}
              onChange={(e) => set(e.target.value === "" ? "" : Number(e.target.value))} aria-label={q.text}
              className="w-40 rounded-xl border-2 border-silver-300 px-4 py-3 text-3xl tabular-nums focus:border-sapphire-700 focus:outline-none" />
          )}
          {q.type === "text" && (
            <textarea rows={3} value={(value as string) || ""} onChange={(e) => set(e.target.value)} placeholder={T.type_answer} aria-label={q.text}
              className="w-full rounded-xl border-2 border-silver-300 px-4 py-3 text-lg focus:border-sapphire-700 focus:outline-none" />
          )}
        </div>
        <ErrorNote message={error} />
        <div className="mt-6 flex gap-3">
          <button type="button" className={`${big} border-2 border-silver-300 bg-surface text-slate-700`} onClick={() => step ? setStep(step - 1) : setActive(null)}>{T.back}</button>
          <button type="button" disabled={q.required && !answered} className={`${big} flex-1 bg-sapphire-700 text-white disabled:opacity-40`} onClick={async () => {
            if (!last) { setStep(step + 1); return; }
            try {
              const clean = Object.fromEntries(Object.entries(answers).filter(([, v]) => v !== ""));
              setResult(await submitMyAssessment(active.id, clean)); setActive(null); setAnswers({}); setStep(0); load(); onDone();
            } catch (e) { setError((e as Error).message); }
          }}>{last ? T.finish : T.next}</button>
        </div>
      </Card>
    );
  }
  if (!list) return <ErrorNote message={error} />;
  if (list.length === 0) return <Card className="p-8 text-center text-lg text-slate-600">{T.forms_none}</Card>;
  return (
    <div className="space-y-3">
      {list.map((f) => (
        <Card key={f.id} className="flex flex-wrap items-center justify-between gap-3 p-5">
          <div><p className="text-xl font-semibold text-slate-900">{f.name}</p><p className="text-base text-slate-600">{f.questions} {T.questions} · {f.minutes} {T.minutes}</p></div>
          <button type="button" className={`${big} bg-sapphire-700 text-white`} onClick={async () => {
            try { setActive(await getMyAssessment(f.id)); setStep(0); setAnswers({}); } catch (e) { setError((e as Error).message); }
          }}>{T.forms_start}</button>
        </Card>
      ))}
    </div>
  );
}

export function MyLabs({ T }: { T: PortalText }) {
  const [labs, setLabs] = useState<{ markers: LabMarker[]; note: string } | null>(null);
  useEffect(() => { getMyLabs().then(setLabs).catch(() => setLabs({ markers: [], note: "" })); }, []);
  if (!labs) return null;
  if (labs.markers.length === 0) return <Card className="p-8 text-center text-lg text-slate-600">{T.labs_none}</Card>;
  const word = (f: string | null) => f === "H" ? T.high : f === "L" ? T.low : f === "N" ? T.in_range : f === "A" ? T.high : T.no_range;
  return (
    <div className="space-y-3">
      {labs.markers.map((m) => (
        <Card key={m.code} className="p-5">
          <p className="text-xl font-semibold text-slate-900">{m.plain_name}</p>
          <p className="mt-1 text-3xl font-semibold tabular-nums text-slate-900">{m.latest.value ?? "—"} <span className="text-lg font-normal text-slate-600">{m.unit}</span></p>
          <p className={`mt-1 text-lg ${m.latest.flag === "N" ? "text-emerald-700" : m.latest.flag ? "text-amber-800" : "text-slate-600"}`}>{word(m.latest.flag)}</p>
          <p className="text-base text-slate-500">{T.labs_latest}: {fmtDay(m.latest.date)}{m.history.length > 1 ? ` · ${m.history.slice(0, -1).map((h) => `${h.value} (${fmtDay(h.date)})`).join(", ")}` : ""}</p>
        </Card>
      ))}
      <p className="text-base text-slate-600">{labs.note}</p>
    </div>
  );
}

/** Shown on the home page only when the clinic has Dexcom set up. */
export function DexcomCard({ T }: { T: PortalText }) {
  const [d, setD] = useState<MyDexcom | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<string | null>(null);
  const load = useCallback(() => getMyDexcom().then(setD).catch(() => setD(null)), []);
  useEffect(() => {
    load();
    const back = new URLSearchParams(window.location.search).get("dexcom");
    if (back) {
      setResult(back === "connected" ? T.dexcom_done : back === "cancelled" ? T.dexcom_cancelled : T.dexcom_failed);
      history.replaceState(null, "", window.location.pathname);
    }
  }, [load, T]);
  if (!d || (!d.available && d.status === "not_connected")) return null;
  return (
    <Card className="p-6">
      <p className="text-xl font-semibold text-slate-900">{T.dexcom_title}</p>
      {result && <p className="mt-2 rounded-lg bg-canvas px-3 py-2 text-lg text-slate-800">{result}</p>}
      {d.status === "needs_reconnect" && <p role="alert" className="mt-2 text-lg text-amber-800">{T.dexcom_reconnect}</p>}
      {d.status === "active" ? (
        <>
          <p className="mt-1 text-lg text-emerald-700">{T.dexcom_connected}</p>
          {d.latest_day && <p className="text-lg text-slate-700">{T.dexcom_last} {fmtDay(d.latest_day.day)}: {d.latest_day.time_in_range_pct}%</p>}
          <button type="button" className="mt-3 text-base font-medium text-slate-600 underline" onClick={async () => { await disconnectDexcom(); load(); }}>{T.dexcom_disconnect}</button>
        </>
      ) : (
        <>
          {d.status === "not_connected" && <p className="mt-1 text-lg text-slate-700">{T.dexcom_intro}</p>}
          <ErrorNote message={error} />
          <button type="button" className={`${big} mt-3 w-full bg-sapphire-700 text-white`} onClick={async () => {
            try { window.location.href = (await connectDexcom()).authorize_url; } catch (e) { setError((e as Error).message); }
          }}>{T.dexcom_connect}</button>
        </>
      )}
    </Card>
  );
}
