"use client";

import React, { useCallback, useEffect, useMemo, useState } from "react";
import { fmtDateTime, fmtDay, getLabInbox, getRoster, LabInboxItem, matchLabMessage, RosterRow } from "@/lib/herald";
import { Badge, Button, Card, ClinicShell, Empty, ErrorNote } from "@/components/ui/kit";

const input = "rounded-lg border border-silver-200 bg-surface px-2.5 py-1.5 text-sm focus:border-sapphire-600 focus:outline-none";

/** Lab results Herald couldn't match to one patient by identifier. Staff choose the patient; Herald never guesses by name. */
export default function LabInboxPage() {
  const [items, setItems] = useState<LabInboxItem[] | null>(null);
  const [patients, setPatients] = useState<RosterRow[]>([]);
  const [error, setError] = useState<string | null>(null);
  const load = useCallback(() => getLabInbox().then((r) => { setItems(r.messages); setError(null); }).catch((e) => setError((e as Error).message)), []);
  useEffect(() => { load(); getRoster().then((r) => setPatients(r.patients)).catch(() => {}); }, [load]);
  return (
    <ClinicShell title="Lab inbox" subtitle="Results from a lab feed that didn't match exactly one patient by MRN. Check the date of birth and identifiers, then choose the patient.">
      <ErrorNote message={error} />
      {!items ? null : items.length === 0 ? <Empty title="Nothing to match" body="Results that match a patient by MRN are filed on their chart automatically." /> : (
        <div className="space-y-3">{items.map((m) => <Row key={m.id} m={m} patients={patients} onDone={load} />)}</div>
      )}
    </ClinicShell>
  );
}

function Row({ m, patients, onDone }: { m: LabInboxItem; patients: RosterRow[]; onDone: () => void }) {
  const [q, setQ] = useState("");
  const [pid, setPid] = useState("");
  const [remember, setRemember] = useState(m.identifiers[0] || "");
  const [error, setError] = useState<string | null>(null);
  const options = useMemo(() => patients.filter((p) => !q || p.name.toLowerCase().includes(q.toLowerCase())).slice(0, 30), [patients, q]);
  return (
    <Card className="space-y-2 p-4 text-sm">
      <div className="flex flex-wrap items-center gap-2">
        <span className="font-semibold text-slate-900">{m.lab}</span>
        {m.abnormal > 0 && <Badge tone="amber">{m.abnormal} outside range</Badge>}
        <span className="text-xs text-slate-500">received {fmtDateTime(m.received_at)}{m.collected ? ` · collected ${fmtDay(m.collected)}` : ""}</span>
      </div>
      <p className="text-slate-700">{m.tests.join(", ")}</p>
      <p className="text-xs text-slate-500">Identifiers on the result: {m.identifiers.join(", ") || "none"}{m.birth_date ? ` · born ${m.birth_date.slice(0, 4)}-${m.birth_date.slice(4, 6)}-${m.birth_date.slice(6, 8)}` : ""}
        {m.candidates.length > 1 ? ` · matches ${m.candidates.length} patients` : ""}</p>
      <div className="flex flex-wrap items-center gap-2">
        <input className={input} placeholder="Find patient" value={q} onChange={(e) => setQ(e.target.value)} />
        <select className={input} value={pid} onChange={(e) => setPid(e.target.value)} aria-label="Patient">
          <option value="">Choose patient</option>
          {options.map((p) => <option key={p.patient_id} value={p.patient_id}>{p.name}, {p.age}</option>)}
        </select>
        {m.identifiers.length > 0 && (
          <select className={input} value={remember} onChange={(e) => setRemember(e.target.value)} aria-label="Remember identifier">
            <option value="">Don&apos;t remember an identifier</option>
            {m.identifiers.map((i) => <option key={i} value={i}>Remember {i} for this patient</option>)}
          </select>
        )}
        <Button disabled={!pid} onClick={async () => {
          try { await matchLabMessage(m.id, pid, remember || undefined); onDone(); } catch (e) { setError((e as Error).message); }
        }}>File on this patient</Button>
      </div>
      <ErrorNote message={error} />
    </Card>
  );
}
