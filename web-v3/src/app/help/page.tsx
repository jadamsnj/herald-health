"use client";

import React, { useState } from "react";
import { STAFF_FAQ } from "@/lib/faq";
import { Card, ClinicShell } from "@/components/ui/kit";

/** Staff help: how Herald fits the clinic's day, in short answers. */
export default function StaffHelp() {
  const [q, setQ] = useState("");
  const match = (s: string) => s.toLowerCase().includes(q.toLowerCase());
  const support = process.env.NEXT_PUBLIC_HERALD_SUPPORT_CONTACT;
  return (
    <ClinicShell title="Help" subtitle="Short answers for clinic staff. Patients have their own help page in the portal, in English and Spanish."
      actions={<input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search help…" aria-label="Search help"
        className="w-64 rounded-lg border border-silver-200 bg-surface px-3 py-1.5 text-sm focus:border-sapphire-600 focus:outline-none" />}>
      <div className="grid gap-4 lg:grid-cols-2">
        {STAFF_FAQ.map((section) => {
          const items = section.items.filter((i) => !q || match(i.q) || match(i.a));
          if (!items.length) return null;
          return (
            <Card key={section.title} className="p-4">
              <h2 className="mb-2 text-sm font-semibold uppercase tracking-wide text-slate-500">{section.title}</h2>
              {items.map((item) => (
                <details key={item.q} className="border-b border-silver-100 py-2 last:border-0" open={Boolean(q)}>
                  <summary className="cursor-pointer text-sm font-medium text-slate-900">{item.q}</summary>
                  <p className="mt-1 text-sm leading-relaxed text-slate-600">{item.a}</p>
                </details>
              ))}
            </Card>
          );
        })}
      </div>
      {support && <p className="mt-4 text-sm text-slate-600">Herald support: {support}</p>}
    </ClinicShell>
  );
}
