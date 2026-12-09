"use client";

import React, { useCallback, useEffect, useState } from "react";
import { AgentSuggestion, getAgentQueue } from "@/lib/herald";
import { ClinicShell, Empty, ErrorNote } from "@/components/ui/kit";
import { SuggestionCard } from "@/components/AgentPanel";

const STATUSES = [{ id: "pending", label: "To decide" }, { id: "approved", label: "Approved" }, { id: "dismissed", label: "Dismissed" }];

/** Every open agent suggestion in one queue, so an admin can clear the morning's decisions in one pass. */
export default function NextStepsPage() {
  const [status, setStatus] = useState("pending");
  const [data, setData] = useState<{ suggestions: AgentSuggestion[]; can_approve: boolean } | null>(null);
  const [error, setError] = useState<string | null>(null);
  const load = useCallback(() => getAgentQueue(status).then((r) => { setData(r); setError(null); }).catch((e) => setError((e as Error).message)), [status]);
  useEffect(() => { load(); }, [load]);
  return (
    <ClinicShell title="Next steps" subtitle="Each morning Herald drafts a step for patients above goal 14+ days or with too few readings, from your clinic's protocol. Admins approve; nothing is sent before that.">
      <div className="mb-4 inline-flex rounded-lg border border-silver-200 bg-surface p-1">
        {STATUSES.map((s) => (
          <button key={s.id} onClick={() => setStatus(s.id)}
            className={`rounded-md px-3 py-1.5 text-sm ${status === s.id ? "bg-sapphire-50 font-medium text-sapphire-800" : "text-slate-600 hover:text-slate-900"}`}>{s.label}</button>
        ))}
      </div>
      <ErrorNote message={error} />
      {!data ? null : data.suggestions.length === 0
        ? <Empty title={status === "pending" ? "Nothing to decide" : "None yet"} body="Suggestions appear after the 6:30 AM review, or when someone selects Review now on a chart." />
        : <div className="space-y-4">{data.suggestions.map((s) => <SuggestionCard key={s.id} s={s} canApprove={data.can_approve} onDone={load} showPatient />)}</div>}
    </ClinicShell>
  );
}
