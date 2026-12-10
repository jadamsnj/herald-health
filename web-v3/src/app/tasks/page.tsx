"use client";

import React, { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { CheckCircle2, Plus } from "lucide-react";
import { CareTask, completeTask, createTask, fmtDay, getTasks, patientHref } from "@/lib/herald";
import { Badge, Button, Card, ClinicShell, Empty, ErrorNote } from "@/components/ui/kit";

/** The care team's follow-ups: what is due today, what is overdue, and who owns it. */
export default function TasksPage() {
  const [scope, setScope] = useState<"mine" | "all">("mine");
  const [status, setStatus] = useState<"open" | "done">("open");
  const [tasks, setTasks] = useState<CareTask[]>([]);
  const [title, setTitle] = useState("");
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(() => getTasks(scope, status).then((r) => { setTasks(r.tasks); setError(null); }).catch((e) => setError((e as Error).message)), [scope, status]);
  useEffect(() => { load(); }, [load]);
  const overdue = tasks.filter((t) => t.overdue).length;

  const toggle = <T extends string>(value: T, options: { id: T; label: string }[], set: (v: T) => void) => (
    <div className="flex rounded-lg border border-silver-200 bg-surface p-1 text-sm shadow-sm">
      {options.map((o) => (
        <button key={o.id} type="button" onClick={() => set(o.id)} className={`rounded-md px-3 py-1 font-medium ${value === o.id ? "bg-sapphire-700 text-white" : "text-slate-600"}`}>{o.label}</button>
      ))}
    </div>
  );

  return (
    <ClinicShell title="Tasks" subtitle={status === "open" ? `${tasks.length} open${overdue ? `, ${overdue} overdue` : ""}. You get a reminder each morning for anything due.` : "Completed follow-ups, with who closed them and when."}
      actions={<>
        {toggle(scope, [{ id: "mine", label: "Mine" }, { id: "all", label: "Whole team" }], setScope)}
        {toggle(status, [{ id: "open", label: "Open" }, { id: "done", label: "Done" }], setStatus)}
      </>}>
      <ErrorNote message={error} />
      <Card className="mb-4 flex flex-wrap gap-2 p-3">
        <input value={title} onChange={(e) => setTitle(e.target.value)} placeholder="Add a task for yourself (open a patient's chart to add one for them)"
          className="min-w-[260px] flex-1 rounded-lg border border-silver-200 px-3 py-2 text-sm" />
        <Button disabled={!title} onClick={async () => { await createTask({ title }); setTitle(""); load(); }}><Plus className="h-4 w-4" /> Add</Button>
      </Card>
      {tasks.length === 0 && <Empty title={status === "open" ? "Nothing due. Nice work." : "No completed tasks yet"} />}
      {tasks.length > 0 && (
        <Card className="divide-y divide-silver-100">
          {tasks.map((t) => (
            <div key={t.id} className="flex flex-wrap items-center justify-between gap-3 p-4">
              <div>
                <p className="text-sm font-medium text-slate-900">{t.title}</p>
                <p className="mt-0.5 flex flex-wrap items-center gap-2 text-xs text-slate-500">
                  {t.patient_id && <Link href={patientHref(t.patient_id)} className="font-medium text-sapphire-700 hover:underline">{t.patient_name}</Link>}
                  <span>Due {fmtDay(t.due_on)}</span>
                  {scope === "all" && <span>· {t.assignee_name}</span>}
                  {t.overdue && <Badge tone="rose">Overdue</Badge>}
                  {t.source.startsWith("rule:") && <Badge tone="amber">From a signal</Badge>}
                </p>
              </div>
              {t.status === "open" && <Button tone="secondary" onClick={async () => { await completeTask(t.id); load(); }}><CheckCircle2 className="h-4 w-4" /> Done</Button>}
            </div>
          ))}
        </Card>
      )}
    </ClinicShell>
  );
}
