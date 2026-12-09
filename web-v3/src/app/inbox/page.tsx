"use client";

import React, { useCallback, useEffect, useRef, useState } from "react";
import { FileText, Lock, Send, Sparkles, Users } from "lucide-react";
import {
  addStaffNote, ClinicNote, draftReply, fmtDateTime, getInbox, getStaffNotes, getStaffThread, InboxThread,
  PortalMessage, sendStaffMessage,
} from "@/lib/herald";
import { Badge, Button, Card, ClinicShell, Empty, ErrorNote } from "@/components/ui/kit";

export default function InboxPage() {
  const [threads, setThreads] = useState<InboxThread[]>([]);
  const [active, setActive] = useState<string | null>(null);
  const [tab, setTab] = useState<"messages" | "notes">("messages");
  const [error, setError] = useState<string | null>(null);

  const loadThreads = useCallback(async () => {
    try { setThreads((await getInbox()).threads); setError(null); } catch (e) { setError((e as Error).message); }
  }, []);

  useEffect(() => {
    const pid = new URLSearchParams(window.location.search).get("patient");
    if (pid) setActive(pid);
    loadThreads();
    const timer = setInterval(loadThreads, 30_000);
    return () => clearInterval(timer);
  }, [loadThreads]);

  useEffect(() => {
    if (!active && threads.length) setActive(threads[0].patient_id);
  }, [threads, active]);

  const name = threads.find((t) => t.patient_id === active)?.patient_name;

  return (
    <ClinicShell title="Inbox" subtitle="Patient messages for whoever is on duty. The assistant drafts; a person always sends.">
      <ErrorNote message={error} />
      <div className="grid min-h-[600px] gap-4 lg:grid-cols-[320px_1fr]">
        <Card className="overflow-hidden">
          <div className="flex items-center gap-2 border-b border-silver-200 px-4 py-3 text-sm font-semibold text-slate-900">
            <Users className="h-4 w-4 text-slate-400" /> Conversations
          </div>
          {threads.length === 0 && <p className="px-4 py-8 text-center text-sm text-slate-500">No patient messages yet.</p>}
          <ul className="divide-y divide-silver-100">
            {threads.map((t) => (
              <li key={t.patient_id}>
                <button type="button" onClick={() => setActive(t.patient_id)}
                  className={`flex w-full items-center justify-between gap-2 px-4 py-3 text-left transition ${active === t.patient_id ? "bg-sapphire-50" : "hover:bg-canvas"}`}>
                  <span className="min-w-0">
                    <span className={`block truncate text-sm ${t.unread ? "font-semibold text-slate-900" : "text-slate-700"}`}>{t.patient_name}</span>
                    <span className="block text-xs text-slate-500">{fmtDateTime(t.last_message_at)}</span>
                  </span>
                  {t.unread > 0 && <span className="rounded-full bg-sapphire-700 px-2 py-0.5 text-[11px] font-semibold text-white">{t.unread}</span>}
                </button>
              </li>
            ))}
          </ul>
        </Card>
        {active ? (
          <Card className="flex flex-col overflow-hidden">
            <div className="flex items-center justify-between border-b border-silver-200 px-4 py-2.5">
              <p className="text-sm font-semibold text-slate-900">{name || "Patient"}</p>
              <div className="flex rounded-lg border border-silver-200 bg-canvas p-0.5 text-xs">
                {(["messages", "notes"] as const).map((t) => (
                  <button key={t} type="button" onClick={() => setTab(t)}
                    className={`rounded-md px-3 py-1 font-medium capitalize ${tab === t ? "bg-surface text-sapphire-700 shadow-sm" : "text-slate-600"}`}>{t}</button>
                ))}
              </div>
            </div>
            {tab === "messages" ? <Conversation patientId={active} onChange={loadThreads} /> : <Notes patientId={active} />}
          </Card>
        ) : <Empty title="Choose a conversation" />}
      </div>
    </ClinicShell>
  );
}

function Conversation({ patientId, onChange }: { patientId: string; onChange: () => void }) {
  const [messages, setMessages] = useState<PortalMessage[]>([]);
  const [text, setText] = useState("");
  const [drafted, setDrafted] = useState(false);
  const [busy, setBusy] = useState<"draft" | "send" | null>(null);
  const [error, setError] = useState<string | null>(null);
  const end = useRef<HTMLDivElement>(null);

  const load = useCallback(async () => {
    try { setMessages((await getStaffThread(patientId)).messages); onChange(); } catch (e) { setError((e as Error).message); }
  }, [patientId, onChange]);
  useEffect(() => { setText(""); setDrafted(false); load(); }, [load]);
  useEffect(() => { end.current?.scrollIntoView({ block: "end" }); }, [messages]);

  const draft = async () => {
    setBusy("draft");
    try { const d = await draftReply(patientId); setText(d.draft); setDrafted(true); } catch (e) { setError((e as Error).message); } finally { setBusy(null); }
  };
  const send = async () => {
    if (!text.trim()) return;
    setBusy("send");
    try { await sendStaffMessage(patientId, text.trim(), drafted); setText(""); setDrafted(false); await load(); }
    catch (e) { setError((e as Error).message); } finally { setBusy(null); }
  };

  return (
    <>
      <div className="flex-1 space-y-3 overflow-y-auto bg-canvas/50 px-4 py-4" style={{ maxHeight: 520 }}>
        {messages.length === 0 && <p className="py-10 text-center text-sm text-slate-500">No messages yet. Start the conversation below.</p>}
        {messages.map((m) => (
          <div key={m.id} className={`flex ${m.author_type === "staff" ? "justify-end" : "justify-start"}`}>
            <div className={`max-w-[75%] rounded-2xl px-3.5 py-2.5 text-sm shadow-sm ${m.author_type === "staff" ? "rounded-br-sm bg-sapphire-700 text-white" : "rounded-bl-sm border border-silver-200 bg-surface text-slate-800"}`}>
              <p className="whitespace-pre-wrap">{m.body}</p>
              <p className={`mt-1 text-[11px] ${m.author_type === "staff" ? "text-sapphire-100" : "text-slate-400"}`}>{m.author_name} · {fmtDateTime(m.created_at)}</p>
            </div>
          </div>
        ))}
        <div ref={end} />
      </div>
      <div className="border-t border-silver-200 p-3">
        <ErrorNote message={error} />
        {drafted && <p className="mb-2 flex items-center gap-1.5 text-xs text-amber-700"><Sparkles className="h-3.5 w-3.5" /> Assistant draft. Review and edit before sending.</p>}
        <textarea value={text} onChange={(e) => setText(e.target.value)} rows={3} placeholder="Write a reply…"
          className="w-full resize-y rounded-lg border border-silver-200 bg-surface px-3 py-2 text-sm focus:border-sapphire-600 focus:outline-none focus:ring-2 focus:ring-sapphire-100" />
        <div className="mt-2 flex justify-between gap-2">
          <Button tone="secondary" onClick={draft} disabled={busy !== null}><Sparkles className="h-4 w-4" /> {busy === "draft" ? "Drafting…" : "Draft with assistant"}</Button>
          <Button onClick={send} disabled={busy !== null || !text.trim()}><Send className="h-4 w-4" /> {busy === "send" ? "Sending…" : "Send"}</Button>
        </div>
      </div>
    </>
  );
}

function Notes({ patientId }: { patientId: string }) {
  const [notes, setNotes] = useState<ClinicNote[]>([]);
  const [title, setTitle] = useState("");
  const [body, setBody] = useState("");
  const [shared, setShared] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const load = useCallback(async () => {
    try { setNotes((await getStaffNotes(patientId)).notes); } catch (e) { setError((e as Error).message); }
  }, [patientId]);
  useEffect(() => { load(); }, [load]);
  const save = async () => {
    try { await addStaffNote(patientId, { title, body, shared_with_patient: shared }); setTitle(""); setBody(""); setShared(false); load(); }
    catch (e) { setError((e as Error).message); }
  };
  return (
    <div className="grid flex-1 gap-4 p-4 lg:grid-cols-2">
      <div className="space-y-2">
        <ErrorNote message={error} />
        <input value={title} onChange={(e) => setTitle(e.target.value)} placeholder="Title"
          className="w-full rounded-lg border border-silver-200 px-3 py-2 text-sm focus:border-sapphire-600 focus:outline-none" />
        <textarea value={body} onChange={(e) => setBody(e.target.value)} rows={6} placeholder="Note"
          className="w-full rounded-lg border border-silver-200 px-3 py-2 text-sm focus:border-sapphire-600 focus:outline-none" />
        <label className="flex items-center gap-2 text-sm text-slate-700">
          <input type="checkbox" checked={shared} onChange={(e) => setShared(e.target.checked)} className="h-4 w-4 rounded border-silver-300" />
          Share with the patient in their portal
        </label>
        <Button onClick={save} disabled={!title.trim() || !body.trim()}><FileText className="h-4 w-4" /> Save note</Button>
      </div>
      <div className="space-y-2 overflow-y-auto" style={{ maxHeight: 520 }}>
        {notes.length === 0 && <p className="text-sm text-slate-500">No notes yet.</p>}
        {notes.map((n) => (
          <div key={n.id} className="rounded-lg border border-silver-200 bg-canvas/50 p-3">
            <div className="flex items-center justify-between gap-2">
              <p className="text-sm font-semibold text-slate-900">{n.title}</p>
              {n.shared_with_patient ? <Badge tone="sapphire">Shared</Badge> : <Badge><Lock className="h-3 w-3" /> Staff only</Badge>}
            </div>
            <p className="mt-1 whitespace-pre-wrap text-sm text-slate-700">{n.body}</p>
            <p className="mt-1 text-[11px] text-slate-400">{n.author_name} · {fmtDateTime(n.created_at)}</p>
          </div>
        ))}
      </div>
    </div>
  );
}
