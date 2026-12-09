"use client";

import React, { useCallback, useEffect, useState } from "react";
import { ArrowBigDown, ArrowBigUp, FileText, Flag, FlaskConical, MessageSquare, Search } from "lucide-react";
import {
  commentForum, createForumPost, fmtDateTime, ForumComment, ForumPostFull, ForumPostItem, getForumPost, getForumPosts, getProtocols,
  Protocol, reportForum, voteForum,
} from "@/lib/herald";
import { Badge, Button, Card, ClinicShell, Empty, ErrorNote } from "@/components/ui/kit";

const input = "rounded-lg border border-silver-200 bg-surface px-2.5 py-1.5 text-sm focus:border-sapphire-600 focus:outline-none";
const KIND: Record<string, React.ReactNode> = {
  protocol: <Badge tone="sapphire"><FileText className="h-3 w-3" /> Protocol</Badge>,
  study: <Badge tone="emerald"><FlaskConical className="h-3 w-3" /> Study results</Badge>,
};
const STUDY_LABEL: Record<string, string> = {
  as_of: "As of", patients: "Patients", sbp_change_90d_median: "Home systolic change at 90 days (mmHg, median)", sbp_change_90d_n: "Patients at 90 days",
  sbp_dropped_5_pct: "Dropped 5+ mmHg (%)", control_rate_pct: "Under goal (%)", adherence_16_of_30_pct: "Measured 16+ of 30 days (%)",
  followups_closed_7d_pct: "Follow-ups closed in 7 days (%)", days_to_treatment_decision_median: "Days to a treatment decision (median)",
  staff_minutes_per_patient_month: "Staff minutes per patient per month",
};

function Votes({ id, score, mine, onChange }: { id: string; score: number; mine: number; onChange: (s: number, m: number) => void }) {
  const cast = async (v: 1 | -1) => { const r = await voteForum(id, mine === v ? 0 : v); onChange(r.score, r.my_vote); };
  return (
    <div className="flex flex-col items-center text-slate-500">
      <button aria-label="Upvote" onClick={() => cast(1)} className={mine === 1 ? "text-sapphire-700" : "hover:text-slate-800"}><ArrowBigUp className="h-5 w-5" /></button>
      <span className="text-sm font-semibold tabular-nums text-slate-800">{score}</span>
      <button aria-label="Downvote" onClick={() => cast(-1)} className={mine === -1 ? "text-rose-700" : "hover:text-slate-800"}><ArrowBigDown className="h-5 w-5" /></button>
    </div>
  );
}

/** Herald Commons: clinics share protocols, study results and how they run the program. No patient details. */
export default function CommonsPage() {
  const [community, setCommunity] = useState("");
  const [sort, setSort] = useState("hot");
  const [q, setQ] = useState("");
  const [data, setData] = useState<{ posts: ForumPostItem[]; communities: Record<string, string> } | null>(null);
  const [open, setOpen] = useState<string | null>(null);
  const [composing, setComposing] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const load = useCallback(() => getForumPosts({ community, sort, q }).then((r) => { setData(r); setError(null); }).catch((e) => setError((e as Error).message)), [community, sort, q]);
  useEffect(() => { load(); }, [load]);
  useEffect(() => { const p = new URLSearchParams(window.location.search).get("post"); if (p) setOpen(p); }, []);
  return (
    <ClinicShell title="Herald Commons" subtitle="Clinics using Herald share protocols, study results and what works. Visible to staff at every Herald clinic. Never post patient details."
      actions={<Button onClick={() => { setComposing(true); setOpen(null); }}>New post</Button>}>
      <ErrorNote message={error} />
      <div className="grid gap-4 lg:grid-cols-[220px_1fr]">
        <Card className="h-fit p-2 text-sm">
          {[["", "All communities"], ...Object.keys(data?.communities || {}).map((k) => [k, k[0].toUpperCase() + k.slice(1)])].map(([k, label]) => (
            <button key={k} onClick={() => { setCommunity(k); setOpen(null); }} title={data?.communities[k]}
              className={`block w-full rounded-md px-3 py-1.5 text-left ${community === k ? "bg-sapphire-50 font-medium text-sapphire-800" : "text-slate-700 hover:bg-silver-100"}`}>{label}</button>
          ))}
        </Card>
        <div className="space-y-3">
          {composing && data && <Composer communities={data.communities} initial={community} onDone={(id) => { setComposing(false); load(); if (id) setOpen(id); }} />}
          {open ? <PostView id={open} onBack={() => { setOpen(null); load(); }} /> : (
            <>
              <div className="flex flex-wrap items-center gap-2">
                <div className="inline-flex rounded-lg border border-silver-200 bg-surface p-1">
                  {["hot", "new", "top"].map((s) => <button key={s} onClick={() => setSort(s)} className={`rounded-md px-3 py-1 text-sm capitalize ${sort === s ? "bg-sapphire-50 font-medium text-sapphire-800" : "text-slate-600"}`}>{s}</button>)}
                </div>
                <label className="flex flex-1 items-center gap-2 rounded-lg border border-silver-200 bg-surface px-3 py-1.5">
                  <Search className="h-4 w-4 text-slate-400" aria-hidden /><input className="flex-1 text-sm outline-none" placeholder="Search posts" value={q} onChange={(e) => setQ(e.target.value)} />
                </label>
              </div>
              {data && data.posts.length === 0 && <Empty title="No posts yet" body="Share your protocol, your first study numbers, or a question for other clinics." />}
              {data?.posts.map((p) => <PostRow key={p.id} p={p} onOpen={() => setOpen(p.id)} />)}
            </>
          )}
        </div>
      </div>
    </ClinicShell>
  );
}

function PostRow({ p, onOpen }: { p: ForumPostItem; onOpen: () => void }) {
  const [v, setV] = useState({ score: p.score, mine: p.my_vote });
  return (
    <Card className="flex gap-3 p-3">
      <Votes id={p.id} score={v.score} mine={v.mine} onChange={(score, mine) => setV({ score, mine })} />
      <button className="flex-1 text-left" onClick={onOpen}>
        <p className="text-xs text-slate-500">{p.community} · {p.clinic_name} · {p.author_name} · {fmtDateTime(p.created_at)}</p>
        <p className="font-semibold text-slate-900">{p.title} {KIND[p.kind]}</p>
        <p className="line-clamp-2 text-sm text-slate-600">{p.excerpt}</p>
        <p className="mt-1 inline-flex items-center gap-1 text-xs text-slate-500"><MessageSquare className="h-3.5 w-3.5" /> {p.comments} comments</p>
      </button>
    </Card>
  );
}

function PostView({ id, onBack }: { id: string; onBack: () => void }) {
  const [p, setP] = useState<ForumPostFull | null>(null);
  const [reply, setReply] = useState("");
  const [error, setError] = useState<string | null>(null);
  const load = useCallback(() => getForumPost(id).then(setP).catch((e) => setError((e as Error).message)), [id]);
  useEffect(() => { load(); }, [load]);
  if (!p) return <ErrorNote message={error} />;
  const top = p.comment_list.filter((c) => !c.parent_id);
  return (
    <div className="space-y-3">
      <button className="text-sm text-sapphire-700 underline" onClick={onBack}>Back to posts</button>
      <Card className="flex gap-3 p-4">
        <Votes id={p.id} score={p.score} mine={p.my_vote} onChange={(score, my_vote) => setP({ ...p, score, my_vote })} />
        <div className="flex-1 space-y-2">
          <p className="text-xs text-slate-500">{p.community} · {p.clinic_name} · {p.author_name} · {fmtDateTime(p.created_at)}{p.status === "held" ? " · held for review" : ""}</p>
          <h2 className="text-lg font-semibold text-slate-900">{p.title} {KIND[p.kind]}</h2>
          <p className="whitespace-pre-wrap text-sm text-slate-800">{p.body}</p>
          {p.attachment?.type === "protocol" && (
            <div className="rounded-lg border border-sapphire-100 bg-sapphire-50/60 p-3 text-sm">
              <p className="font-medium text-slate-900">{p.attachment.name} v{p.attachment.version}</p>
              <ol className="mt-1 list-decimal space-y-1 pl-5">{p.attachment.rules.steps.map((s) => <li key={s.id}>{s.do}{s.options.length ? ` Options: ${s.options.join("; ")}.` : ""}</li>)}</ol>
              <p className="mt-1 text-xs text-slate-500">Needs {p.attachment.rules.min_valid_days} days with readings in 14 · recheck after {p.attachment.rules.recheck_days} days</p>
            </div>
          )}
          {p.attachment?.type === "study" && (
            <table className="w-full text-sm"><tbody>
              {Object.entries(p.attachment.metrics).filter(([k]) => k !== "suppressed_note").map(([k, v]) => (
                <tr key={k} className="border-t border-silver-100"><td className="py-1 pr-3 text-slate-600">{STUDY_LABEL[k] || k}</td><td className="py-1 font-medium tabular-nums">{v ?? "Not shared (fewer than 11 patients)"}</td></tr>
              ))}
            </tbody></table>
          )}
          {!p.own_clinic && <button className="inline-flex items-center gap-1 text-xs text-slate-500 hover:text-rose-700" onClick={async () => { await reportForum(p.id); load(); }}><Flag className="h-3 w-3" /> Report</button>}
        </div>
      </Card>
      <Card className="space-y-2 p-4">
        <textarea className={`${input} h-20 w-full`} placeholder="Add a comment (no patient details)" value={reply} onChange={(e) => setReply(e.target.value)} />
        <ErrorNote message={error} />
        <Button disabled={!reply.trim()} onClick={async () => { try { await commentForum(p.id, reply); setReply(""); setError(null); load(); } catch (e) { setError((e as Error).message); } }}>Comment</Button>
      </Card>
      {top.map((c) => <CommentTree key={c.id} c={c} all={p.comment_list} postId={p.id} onChange={load} />)}
    </div>
  );
}

function CommentTree({ c, all, postId, onChange }: { c: ForumComment; all: ForumComment[]; postId: string; onChange: () => void }) {
  const [replying, setReplying] = useState(false);
  const [text, setText] = useState("");
  const [error, setError] = useState<string | null>(null);
  const kids = all.filter((x) => x.parent_id === c.id);
  return (
    <div className="ml-2 border-l-2 border-silver-200 pl-3">
      <div className="flex gap-2 py-1.5">
        <Votes id={c.id} score={c.score} mine={c.my_vote} onChange={() => onChange()} />
        <div className="flex-1 text-sm">
          <p className="text-xs text-slate-500">{c.clinic_name} · {c.author_name} · {fmtDateTime(c.created_at)}</p>
          <p className="whitespace-pre-wrap text-slate-800">{c.body}</p>
          <button className="text-xs text-sapphire-700" onClick={() => setReplying(!replying)}>Reply</button>
          {replying && (
            <div className="mt-1 space-y-1">
              <textarea className={`${input} h-16 w-full`} value={text} onChange={(e) => setText(e.target.value)} />
              <ErrorNote message={error} />
              <Button disabled={!text.trim()} onClick={async () => { try { await commentForum(postId, text, c.id); setText(""); setReplying(false); onChange(); } catch (e) { setError((e as Error).message); } }}>Reply</Button>
            </div>
          )}
        </div>
      </div>
      {kids.map((k) => <CommentTree key={k.id} c={k} all={all} postId={postId} onChange={onChange} />)}
    </div>
  );
}

function Composer({ communities, initial, onDone }: { communities: Record<string, string>; initial: string; onDone: (id?: string) => void }) {
  const [community, setCommunity] = useState(initial || "questions");
  const [title, setTitle] = useState("");
  const [body, setBody] = useState("");
  const [share, setShare] = useState<"none" | "protocol" | "study">("none");
  const [protocols, setProtocols] = useState<Protocol[]>([]);
  const [protocolId, setProtocolId] = useState("");
  const [confirm, setConfirm] = useState(false);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => { getProtocols().then((r) => { setProtocols(r.protocols.filter((p) => p.status !== "retired")); setProtocolId(r.protocols[0]?.id || ""); }).catch(() => {}); }, []);
  return (
    <Card className="space-y-2 p-4 text-sm">
      <div className="flex flex-wrap gap-2">
        <select className={input} value={community} onChange={(e) => setCommunity(e.target.value)} aria-label="Community">
          {Object.entries(communities).map(([k, d]) => <option key={k} value={k}>{d}</option>)}
        </select>
        <select className={input} value={share} onChange={(e) => setShare(e.target.value as "none" | "protocol" | "study")} aria-label="Attach">
          <option value="none">No attachment</option><option value="protocol">Attach our protocol</option><option value="study">Attach our study numbers</option>
        </select>
        {share === "protocol" && <select className={input} value={protocolId} onChange={(e) => setProtocolId(e.target.value)}>{protocols.map((p) => <option key={p.id} value={p.id}>{p.name} v{p.version}</option>)}</select>}
      </div>
      <input className={`${input} w-full`} placeholder="Title" value={title} onChange={(e) => setTitle(e.target.value)} />
      <textarea className={`${input} h-28 w-full`} placeholder="What did you try, and what happened?" value={body} onChange={(e) => setBody(e.target.value)} />
      {share === "study" && <p className="text-xs text-slate-500">Shares rates and medians from your Study page. Any number built on fewer than 11 patients is left out.</p>}
      <label className="flex items-start gap-2 text-slate-700"><input type="checkbox" checked={confirm} onChange={(e) => setConfirm(e.target.checked)} className="mt-0.5" />
        This post has no patient names, dates, record numbers or other details that could identify a patient.</label>
      <ErrorNote message={error} />
      <div className="flex gap-2">
        <Button disabled={!confirm || title.trim().length < 5 || !body.trim() || (share === "protocol" && !protocolId)} onClick={async () => {
          try {
            const r = await createForumPost({ community, title, body, no_patient_details: confirm, share_protocol_id: share === "protocol" ? protocolId : undefined, share_study: share === "study" });
            onDone(r.id);
          } catch (e) { setError((e as Error).message); }
        }}>Post</Button>
        <Button tone="secondary" onClick={() => onDone()}>Cancel</Button>
      </div>
    </Card>
  );
}
