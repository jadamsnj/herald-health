"use client";

import React, { useCallback, useEffect, useRef, useState } from "react";
import Link from "next/link";
import {
  Home, Activity, ClipboardList, FileText, FlaskConical, HeartPulse, MessageCircle, Send, ShieldCheck, Sparkles } from "lucide-react";
import {
  askAssistant, ClinicNote, exchangeInvite, fmtDateTime, fmtDay, getMyAssessments, getMyData, getMyMessages, getMyNotes, HeraldError, MyData,
  PortalMessage, requestSignInLink, sendMyMessage, setMyLanguage,
} from "@/lib/herald";
import { Lang, PORTAL_TEXT, PortalText, savedLang } from "@/lib/portalText";
import { DexcomCard, MyLabs, Questionnaires } from "@/components/PortalExtras";

const LangContext = React.createContext<{ lang: Lang; T: PortalText; toggle: () => void }>({ lang: "en", T: PORTAL_TEXT.en, toggle: () => undefined });
const useT = () => React.useContext(LangContext);
import { BPChart } from "@/components/BPChart";
import { useBranding } from "@/lib/useBranding";
import { Badge, bpTone, Button, Card, ErrorNote, Stat } from "@/components/ui/kit";

type Tab = "home" | "readings" | "forms" | "labs" | "messages" | "notes" | "assistant";

export default function PatientPortal() {
  const [state, setState] = useState<"loading" | "signed_out" | "ready">("loading");
  const [data, setData] = useState<MyData | null>(null);
  const [days, setDays] = useState(30);
  const [tab, setTab] = useState<Tab>("home");
  const [error, setError] = useState<string | null>(null);
  const [lang, setLang] = useState<Lang>("en");
  const [waiting, setWaiting] = useState(0);
  useEffect(() => {
    const initial = savedLang() || (navigator.language?.toLowerCase().startsWith("es") ? "es" : "en");
    setLang(initial);
    // Coming back from Dexcom: open the home tab where the Dexcom card shows the result.
    if (new URLSearchParams(window.location.search).get("dexcom")) setTab("home");
  }, []);

  const load = useCallback(async () => {
    try {
      const d = await getMyData(days);
      setData(d); setState("ready"); setError(null);
      if (d.language) { setLang(d.language); window.localStorage.setItem("herald_lang", d.language); }
      getMyAssessments().then((r) => setWaiting(r.waiting.length)).catch(() => setWaiting(0));
    }
    catch (e) {
      if (e instanceof HeraldError && e.status === 401) setState("signed_out");
      else { setError((e as Error).message); setState("ready"); }
    }
  }, [days]);
  useEffect(() => {
    // A texted sign-in link lands here as /portal#token=...; trade it for the session cookie, then drop it from the URL.
    const token = new URLSearchParams(window.location.hash.slice(1)).get("token");
    if (!token) { load(); return; }
    history.replaceState(null, "", window.location.pathname);
    exchangeInvite(token).catch((e) => setError((e as Error).message)).finally(load);
  }, [load]);

  const toggle = async () => {
    const next: Lang = lang === "es" ? "en" : "es";
    setLang(next); window.localStorage.setItem("herald_lang", next);
    if (state === "ready") { await setMyLanguage(next).catch(() => undefined); load(); }
  };
  const T = PORTAL_TEXT[lang];
  const ctx = { lang, T, toggle };

  if (state === "loading") return <LangContext.Provider value={ctx}><Frame><p className="py-20 text-center text-sm text-slate-500">{T.loading}</p></Frame></LangContext.Provider>;
  if (state === "signed_out") return <LangContext.Provider value={ctx}><Frame><SignIn /></Frame></LangContext.Provider>;

  const tabs: { id: Tab; label: string; icon: React.ElementType; badge?: number }[] = [
    { id: "home", label: T.tab_home, icon: Home },
    { id: "readings", label: T.tab_readings, icon: HeartPulse },
    { id: "forms", label: T.tab_forms, icon: ClipboardList, badge: waiting },
    { id: "labs", label: T.tab_labs, icon: FlaskConical },
    { id: "messages", label: T.tab_messages, icon: MessageCircle },
    { id: "notes", label: T.tab_notes, icon: FileText },
    { id: "assistant", label: T.tab_assistant, icon: Sparkles },
  ];

  return (
    <LangContext.Provider value={ctx}>
    <Frame>
      <nav className="mb-5 flex gap-1 overflow-x-auto rounded-xl border border-silver-200 bg-surface p-1 shadow-sm">
        {tabs.map((t) => {
          const Icon = t.icon;
          return (
            <button key={t.id} type="button" onClick={() => setTab(t.id)}
              className={`flex min-h-[48px] flex-1 items-center justify-center gap-1.5 whitespace-nowrap rounded-lg px-3 py-2 text-base font-medium ${tab === t.id ? "bg-sapphire-700 text-white" : "text-slate-600 hover:bg-canvas"}`}>
              <Icon className="h-4 w-4" /> {t.label}
              {t.badge ? <span className="ml-1 rounded-full bg-rose-600 px-1.5 text-xs font-semibold text-white">{t.badge}</span> : null}
            </button>
          );
        })}
      </nav>
      <ErrorNote message={error} />
      {tab === "home" && data && <HomeCard data={data} onOpen={setTab} waiting={waiting} />}
      {tab === "readings" && data && <Readings data={data} days={days} setDays={setDays} />}
      {tab === "forms" && <Questionnaires T={T} onDone={() => { load(); }} onHome={() => setTab("home")} />}
      {tab === "labs" && <MyLabs T={T} />}
      {tab === "messages" && <Messages />}
      {tab === "notes" && <Notes />}
      {tab === "assistant" && <Assistant />}
    </Frame>
    </LangContext.Provider>
  );
}

/** First screen for patients: one number, the goal, one next step. Large, high-contrast, plain words. */
function HomeCard({ data, onOpen, waiting }: { data: MyData; onOpen: (t: Tab) => void; waiting: number }) {
  const { T } = useT();
  const h = data.home;
  const avg = h.week_average;
  return (
    <div className="space-y-4">
      {h.alert_notice && (
        <div role="alert" className="rounded-2xl border-2 border-rose-300 bg-rose-50 p-5 text-lg leading-relaxed text-rose-900">{h.alert_notice}</div>
      )}
      <Card className="p-6 sm:p-8">
        <p className="text-lg text-slate-700">{T.bp_this_week}</p>
        <p className={`mt-1 text-6xl font-semibold tabular-nums ${avg ? (h.at_goal ? "text-emerald-700" : "text-slate-900") : "text-slate-500"}`}>
          {avg ? `${avg.systolic}/${avg.diastolic}` : "—"}
        </p>
        <p className="mt-2 text-lg text-slate-700">{T.goal_under} {h.goal.systolic}/{h.goal.diastolic}</p>
        <p className="mt-1 text-lg text-slate-700">{h.status}</p>
        <div className="mt-6" aria-label={`${h.days_measured} of ${h.days_in_week} days measured`}>
          <p className="text-lg font-medium text-slate-900">{h.days_measured} {T.of} {h.days_in_week} {T.days_done}</p>
          <div className="mt-2 flex gap-1.5">
            {Array.from({ length: h.days_in_week }, (_, i) => (
              <span key={i} className={`h-4 flex-1 rounded-full ${i < h.days_measured ? "bg-emerald-600" : "bg-silver-200"}`} />
            ))}
          </div>
        </div>
      </Card>
      {waiting > 0 && (
        <button type="button" onClick={() => onOpen("forms")} className="w-full rounded-2xl border-2 border-sapphire-600 bg-sapphire-50 p-5 text-left text-xl font-semibold text-sapphire-800">
          {T.forms_waiting} → {T.forms_start}
        </button>
      )}
      <Card className="p-6">
        <p className="text-base font-semibold uppercase tracking-wide text-slate-500">{T.next_step}</p>
        <p className="mt-1 text-xl leading-relaxed text-slate-900">{h.next_step}</p>
      </Card>
      <div className="grid gap-3 sm:grid-cols-2">
        <button type="button" onClick={() => onOpen("messages")} className="min-h-[56px] rounded-xl bg-sapphire-700 px-4 py-3 text-lg font-semibold text-white shadow-sm">{T.message_team}</button>
        <button type="button" onClick={() => onOpen("readings")} className="min-h-[56px] rounded-xl border-2 border-silver-300 bg-surface px-4 py-3 text-lg font-semibold text-slate-800">{T.see_readings}</button>
      </div>
      <DexcomCard T={T} />
      <p className="text-base text-slate-600">{T.call_911}</p>
    </div>
  );
}

function Frame({ children }: { children: React.ReactNode }) {
  const { T, toggle } = useT();
  const { name: clinicName } = useBranding("Your care team");
  return (
    <div className="min-h-screen bg-canvas">
      <header className="border-b border-silver-200 bg-surface">
        <div className="mx-auto flex max-w-4xl items-center justify-between px-4 py-3">
          <div className="flex items-center gap-2.5">
            <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-sapphire-700 text-white"><ShieldCheck className="h-4 w-4" /></div>
            <div>
              <p className="text-sm font-semibold text-slate-900">Herald Health</p>
              <p className="text-[11px] text-slate-500">{clinicName}</p>
            </div>
          </div>
          <div className="flex items-center gap-3">
            <button type="button" onClick={toggle} className="min-h-[40px] rounded-lg border-2 border-sapphire-700 px-3 text-base font-semibold text-sapphire-800">{T.language}</button>
            <Link href="/portal/help" className="text-base font-medium text-sapphire-700 hover:underline">{T.help}</Link>
            <Link href="/connect" className="text-base font-medium text-sapphire-700 hover:underline">{T.devices}</Link>
          </div>
        </div>
      </header>
      <main className="mx-auto max-w-4xl px-4 py-6">{children}</main>
      <footer className="mx-auto max-w-4xl px-4 pb-8 text-xs text-slate-500">
        {T.footer}
      </footer>
    </div>
  );
}

function Readings({ data, days, setDays }: { data: MyData; days: number; setDays: (d: number) => void }) {
  const { T } = useT();
  const avg = data.summary.bp_average_14d;
  const latest = data.blood_pressure[data.blood_pressure.length - 1];
  const weight = data.weight[data.weight.length - 1];
  return (
    <div className="space-y-4">
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        <Stat label={T.bp_14} value={avg ? `${avg.systolic}/${avg.diastolic}` : "—"}
          hint={avg ? `${avg.readings} ${T.readings}` : T.no_recent} tone={bpTone(avg?.systolic, avg?.diastolic)} />
        <Stat label={T.bp_latest} value={latest ? `${latest.systolic}/${latest.diastolic}` : "—"}
          hint={latest ? fmtDateTime(latest.measured_at) : T.no_reading} tone={bpTone(latest?.systolic, latest?.diastolic)} />
        <Stat label={T.rhr_21} value={data.summary.resting_hr_average_21d ? `${data.summary.resting_hr_average_21d} bpm` : "—"} />
        <Stat label={T.weight} value={weight ? `${weight.weight} ${weight.unit}` : "—"} hint={weight ? fmtDay(weight.measured_at) : undefined} />
      </div>
      <Card className="p-4">
        <div className="mb-3 flex items-center justify-between">
          <h2 className="text-sm font-semibold text-slate-900">{T.home_bp}</h2>
          <select value={days} onChange={(e) => setDays(Number(e.target.value))} className="rounded-lg border border-silver-200 bg-surface px-2 py-1 text-sm">
            <option value={14}>{T.days_14}</option><option value={30}>{T.days_30}</option><option value={90}>{T.days_90}</option>
          </select>
        </div>
        <BPChart points={data.blood_pressure} />
      </Card>
      <Card className="overflow-hidden">
        <h2 className="flex items-center gap-2 border-b border-silver-200 px-4 py-3 text-sm font-semibold text-slate-900"><Activity className="h-4 w-4 text-slate-400" /> {T.recovery}</h2>
        {data.recovery.length === 0 ? <p className="px-4 py-6 text-sm text-slate-500">{T.no_wearable}</p> : (
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead className="bg-canvas text-left text-xs uppercase tracking-wide text-slate-500">
                <tr><th className="px-4 py-2">{T.date}</th><th className="px-4 py-2">{T.resting_hr}</th><th className="px-4 py-2">{T.hrv}</th><th className="px-4 py-2">{T.sleep}</th><th className="px-4 py-2">{T.source}</th></tr>
              </thead>
              <tbody className="divide-y divide-silver-100 tabular-nums">
                {[...data.recovery].reverse().map((r) => (
                  <tr key={r.date}>
                    <td className="px-4 py-2 text-slate-700">{fmtDay(r.date)}</td>
                    <td className="px-4 py-2">{r.resting_hr_bpm ?? "—"}{r.resting_hr_bpm ? " bpm" : ""}</td>
                    <td className="px-4 py-2">{r.hrv_ms ?? "—"}{r.hrv_ms ? " ms" : ""}</td>
                    <td className="px-4 py-2">{r.sleep_minutes ? `${Math.floor(r.sleep_minutes / 60)}h ${r.sleep_minutes % 60}m` : "—"}</td>
                    <td className="px-4 py-2 text-slate-500">{r.source.replace("ow:", "")}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </Card>
    </div>
  );
}

function Messages() {
  const { T } = useT();
  const [messages, setMessages] = useState<PortalMessage[]>([]);
  const [notice, setNotice] = useState("");
  const [text, setText] = useState("");
  const [error, setError] = useState<string | null>(null);
  const end = useRef<HTMLDivElement>(null);
  const load = useCallback(async () => {
    try { const r = await getMyMessages(); setMessages(r.messages); setNotice(r.notice); } catch (e) { setError((e as Error).message); }
  }, []);
  useEffect(() => { load(); const t = setInterval(load, 30_000); return () => clearInterval(t); }, [load]);
  useEffect(() => { end.current?.scrollIntoView({ block: "end" }); }, [messages]);
  const send = async () => {
    if (!text.trim()) return;
    try { await sendMyMessage(text.trim()); setText(""); load(); } catch (e) { setError((e as Error).message); }
  };
  return (
    <Card className="flex flex-col overflow-hidden">
      <p className="border-b border-silver-200 bg-amber-50 px-4 py-2 text-xs text-amber-800">{notice || "Messages are read during clinic hours."}</p>
      <div className="space-y-3 overflow-y-auto px-4 py-4" style={{ maxHeight: 480 }}>
        {messages.length === 0 && <p className="py-8 text-center text-sm text-slate-500">{T.messages_empty}</p>}
        {messages.map((m) => (
          <div key={m.id} className={`flex ${m.author_type === "patient" ? "justify-end" : "justify-start"}`}>
            <div className={`max-w-[80%] rounded-2xl px-3.5 py-2.5 text-sm ${m.author_type === "patient" ? "rounded-br-sm bg-sapphire-700 text-white" : "rounded-bl-sm border border-silver-200 bg-canvas text-slate-800"}`}>
              <p className="whitespace-pre-wrap">{m.body}</p>
              <p className={`mt-1 text-[11px] ${m.author_type === "patient" ? "text-sapphire-100" : "text-slate-400"}`}>{m.author_type === "patient" ? T.you : m.author_name} · {fmtDateTime(m.created_at)}</p>
            </div>
          </div>
        ))}
        <div ref={end} />
      </div>
      <div className="border-t border-silver-200 p-3">
        <ErrorNote message={error} />
        <div className="flex gap-2">
          <textarea value={text} onChange={(e) => setText(e.target.value)} rows={2} placeholder={T.write_team}
            className="flex-1 resize-none rounded-lg border border-silver-200 px-3 py-2 text-sm focus:border-sapphire-600 focus:outline-none" />
          <Button onClick={send} disabled={!text.trim()}><Send className="h-4 w-4" /> {T.send}</Button>
        </div>
      </div>
    </Card>
  );
}

function Notes() {
  const { T } = useT();
  const [notes, setNotes] = useState<ClinicNote[] | null>(null);
  useEffect(() => { getMyNotes().then((r) => setNotes(r.notes)).catch(() => setNotes([])); }, []);
  if (!notes) return null;
  if (notes.length === 0) return <Card className="p-8 text-center text-sm text-slate-500">{T.notes_empty}</Card>;
  return (
    <div className="space-y-3">
      {notes.map((n) => (
        <Card key={n.id} className="p-4">
          <div className="flex items-center justify-between gap-2">
            <h3 className="font-semibold text-slate-900">{n.title}</h3>
            <Badge tone="sapphire">{fmtDay(n.created_at)}</Badge>
          </div>
          <p className="mt-2 whitespace-pre-wrap text-sm text-slate-700">{n.body}</p>
          <p className="mt-2 text-xs text-slate-500">{n.author_name}</p>
        </Card>
      ))}
    </div>
  );
}

function Assistant() {
  const { T } = useT();
  const [q, setQ] = useState("");
  const [log, setLog] = useState<{ q: string; a: string }[]>([]);
  const [disclaimer, setDisclaimer] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const ask = async (question: string) => {
    if (!question.trim()) return;
    setBusy(true);
    try { const r = await askAssistant(question.trim()); setLog((l) => [...l, { q: question.trim(), a: r.answer }]); setDisclaimer(r.disclaimer); setQ(""); }
    catch (e) { setError((e as Error).message); } finally { setBusy(false); }
  };
  const starters = T.assistant_starters;
  return (
    <Card className="p-4">
      <p className="text-base text-slate-600">{T.assistant_intro}</p>
      <div className="mt-3 flex flex-wrap gap-2">
        {starters.map((s) => <button key={s} type="button" onClick={() => ask(s)} className="rounded-full border border-silver-200 bg-canvas px-3 py-1 text-xs text-slate-700 hover:border-sapphire-600">{s}</button>)}
      </div>
      <div className="mt-4 space-y-4">
        {log.map((x, i) => (
          <div key={i} className="space-y-2">
            <p className="ml-auto max-w-[80%] rounded-2xl rounded-br-sm bg-sapphire-700 px-3.5 py-2 text-sm text-white">{x.q}</p>
            <p className="max-w-[90%] whitespace-pre-wrap rounded-2xl rounded-bl-sm border border-silver-200 bg-canvas px-3.5 py-2.5 text-sm text-slate-800">{x.a}</p>
          </div>
        ))}
      </div>
      <ErrorNote message={error} />
      <div className="mt-4 flex gap-2">
        <input value={q} onChange={(e) => setQ(e.target.value)} onKeyDown={(e) => e.key === "Enter" && ask(q)} placeholder={T.ask_placeholder}
          className="flex-1 rounded-lg border border-silver-200 px-3 py-2 text-sm focus:border-sapphire-600 focus:outline-none" />
        <Button onClick={() => ask(q)} disabled={busy || !q.trim()}><Sparkles className="h-4 w-4" /> {busy ? T.thinking : T.ask}</Button>
      </div>
      {disclaimer && <p className="mt-3 text-xs text-slate-500">{disclaimer}</p>}
    </Card>
  );
}

function SignIn() {
  const { T } = useT();
  const [phone, setPhone] = useState("");
  const [sent, setSent] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const submit = async () => {
    try { setSent((await requestSignInLink(phone.trim())).status); setError(null); } catch (e) { setError((e as Error).message); }
  };
  return (
    <Card className="mx-auto max-w-md p-6">
      <h1 className="font-serif text-2xl text-slate-900">{T.signin_title}</h1>
      <p className="mt-1 text-base text-slate-600">{T.signin_body}</p>
      <ErrorNote message={error} />
      {sent ? <p className="mt-4 rounded-lg border border-emerald-200 bg-emerald-50 px-3 py-2 text-sm text-emerald-800">{sent}</p> : (
        <div className="mt-4 space-y-3">
          <input type="tel" value={phone} onChange={(e) => setPhone(e.target.value)} placeholder="+15555550123"
            className="w-full rounded-lg border border-silver-200 px-3 py-2 text-sm focus:border-sapphire-600 focus:outline-none" />
          <Button onClick={submit} disabled={!/^\+[1-9]\d{7,14}$/.test(phone.trim())} className="w-full">{T.signin_button}</Button>
        </div>
      )}
      <p className="mt-4 text-sm text-slate-500">{T.signin_new}</p>
    </Card>
  );
}
