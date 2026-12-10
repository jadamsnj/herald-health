"use client";

import React, { useEffect, useState } from "react";
import { Save } from "lucide-react";
import { Channel, DigestSettings, getDigestSettings, saveDigestSettings, StaffRole } from "@/lib/herald";
import { Button, Card, ClinicShell, ErrorNote } from "@/components/ui/kit";
import { BrowserPushCard } from "@/components/BrowserPushCard";
import { CalendarFeedsCard } from "@/components/CalendarFeedsCard";

const ROLES: { id: StaffRole; label: string; help: string }[] = [
  { id: "clinician", label: "Clinician", help: "Gets the 7 AM worklist." },
  { id: "care_coordinator", label: "Care coordinator", help: "Also gets 14-day blood pressure pattern pings and daily reminders." },
  { id: "on_call", label: "On call", help: "Paged for very high readings and first to see new patient messages." },
];
const CHANNELS: { id: Channel; label: string }[] = [
  { id: "web", label: "In the app and browser" }, { id: "email", label: "Email" }, { id: "sms", label: "Text message" },
];

export default function SettingsPage() {
  const [s, setS] = useState<DigestSettings | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [saved, setSaved] = useState(false);

  useEffect(() => { getDigestSettings().then(setS).catch((e) => setError((e as Error).message)); }, []);
  if (!s) return <ClinicShell title="Notification settings"><ErrorNote message={error} /></ClinicShell>;

  const toggle = (c: Channel) => setS({ ...s, channels: s.channels.includes(c) ? s.channels.filter((x) => x !== c) : [...s.channels, c] });
  const save = async () => {
    setSaved(false);
    try { setS(await saveDigestSettings(s)); setSaved(true); setError(null); } catch (e) { setError((e as Error).message); }
  };

  return (
    <ClinicShell title="Notification settings" subtitle="How you receive the 7 AM worklist, blood pressure alerts and patient messages.">
      <Card className="max-w-2xl space-y-6 p-6">
        <ErrorNote message={error} />
        <fieldset>
          <legend className="text-sm font-semibold text-slate-900">Your role</legend>
          <div className="mt-2 space-y-2">
            {ROLES.map((r) => (
              <label key={r.id} className={`flex cursor-pointer gap-3 rounded-lg border p-3 ${s.role === r.id ? "border-sapphire-600 bg-sapphire-50" : "border-silver-200"}`}>
                <input type="radio" name="role" checked={s.role === r.id} onChange={() => setS({ ...s, role: r.id })} className="mt-1" />
                <span><span className="block text-sm font-medium text-slate-900">{r.label}</span><span className="text-xs text-slate-500">{r.help}</span></span>
              </label>
            ))}
          </div>
        </fieldset>
        <fieldset>
          <legend className="text-sm font-semibold text-slate-900">Channels</legend>
          <div className="mt-2 flex flex-wrap gap-2">
            {CHANNELS.map((c) => (
              <label key={c.id} className={`flex cursor-pointer items-center gap-2 rounded-lg border px-3 py-2 text-sm ${s.channels.includes(c.id) ? "border-sapphire-600 bg-sapphire-50 text-sapphire-800" : "border-silver-200 text-slate-700"}`}>
                <input type="checkbox" checked={s.channels.includes(c.id)} onChange={() => toggle(c.id)} /> {c.label}
              </label>
            ))}
          </div>
        </fieldset>
        <div className="grid gap-4 sm:grid-cols-2">
          <label className="text-sm">
            <span className="font-medium text-slate-900">Email</span>
            <input type="email" value={s.email || ""} onChange={(e) => setS({ ...s, email: e.target.value || null })}
              className="mt-1 w-full rounded-lg border border-silver-200 px-3 py-2 focus:border-sapphire-600 focus:outline-none" />
          </label>
          <label className="text-sm">
            <span className="font-medium text-slate-900">Mobile (international format)</span>
            <input type="tel" placeholder="+15555550123" value={s.phone_e164 || ""} onChange={(e) => setS({ ...s, phone_e164: e.target.value || null })}
              className="mt-1 w-full rounded-lg border border-silver-200 px-3 py-2 focus:border-sapphire-600 focus:outline-none" />
          </label>
        </div>
        <label className="flex items-center gap-2 text-sm text-slate-700">
          <input type="checkbox" checked={s.sms_only_when_action_required} onChange={(e) => setS({ ...s, sms_only_when_action_required: e.target.checked })} />
          Text me the worklist only when a patient needs action
        </label>
        <p className="text-xs text-slate-500">Email and text messages contain counts and a sign-in link only, never patient names or readings.</p>
        <div className="flex items-center gap-3">
          <Button onClick={save}><Save className="h-4 w-4" /> Save settings</Button>
          {saved && <span className="text-sm text-emerald-700">Saved.</span>}
        </div>
      </Card>
      <div className="mt-6 space-y-6">
        <BrowserPushCard />
        <CalendarFeedsCard />
      </div>
    </ClinicShell>
  );
}
