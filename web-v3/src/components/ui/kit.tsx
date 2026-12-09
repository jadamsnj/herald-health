"use client";

import React from "react";
import { TopCommandBar } from "@/components/TopCommandBar";

export function ClinicShell({ title, subtitle, actions, children }: {
  title: string; subtitle?: string; actions?: React.ReactNode; children: React.ReactNode;
}) {
  return (
    <div className="min-h-screen bg-canvas">
      <TopCommandBar />
      <main className="mx-auto max-w-[1400px] px-4 py-6 sm:px-6">
        <div className="mb-5 flex flex-wrap items-end justify-between gap-3">
          <div>
            <h1 className="font-serif text-3xl tracking-tight text-slate-900">{title}</h1>
            {subtitle && <p className="mt-1 text-sm text-slate-500">{subtitle}</p>}
          </div>
          {actions && <div className="flex flex-wrap items-center gap-2">{actions}</div>}
        </div>
        {children}
      </main>
    </div>
  );
}

export function Card({ children, className = "" }: { children: React.ReactNode; className?: string }) {
  return <section className={`rounded-xl border border-silver-200 bg-surface shadow-clinical ${className}`}>{children}</section>;
}

type Tone = "rose" | "amber" | "emerald" | "sapphire" | "slate";
const TONES: Record<Tone, string> = {
  rose: "border-rose-200 bg-rose-50 text-rose-700",
  amber: "border-amber-200 bg-amber-50 text-amber-800",
  emerald: "border-emerald-200 bg-emerald-50 text-emerald-700",
  sapphire: "border-sapphire-100 bg-sapphire-50 text-sapphire-700",
  slate: "border-silver-200 bg-silver-100 text-slate-600",
};

export function Badge({ tone = "slate", children }: { tone?: Tone; children: React.ReactNode }) {
  return <span className={`inline-flex items-center gap-1 rounded-full border px-2 py-0.5 text-[11px] font-semibold ${TONES[tone]}`}>{children}</span>;
}

export function tierTone(tier?: string | null): Tone {
  if (tier === "ACTION_REQUIRED") return "rose";
  if (tier === "WATCH_LIST") return "amber";
  if (tier === "STABLE") return "emerald";
  return "slate";
}

export function tierLabel(tier?: string | null) {
  if (!tier) return "Not scored";
  return ({ ACTION_REQUIRED: "Action required", WATCH_LIST: "Watch list", STABLE: "Stable",
            MISSING_SYNC: "Missing sync", INSUFFICIENT_DATA: "Calibrating" } as Record<string, string>)[tier] || tier;
}

export function bpTone(systolic?: number | null, diastolic?: number | null): Tone {
  if (systolic == null || diastolic == null) return "slate";
  if (systolic >= 180 || diastolic >= 120) return "rose";
  if (systolic >= 130 || diastolic >= 80) return "amber";
  return "emerald";
}

export function Button({ children, onClick, tone = "primary", disabled, type = "button", className = "" }: {
  children: React.ReactNode; onClick?: () => void; tone?: "primary" | "secondary" | "ghost";
  disabled?: boolean; type?: "button" | "submit"; className?: string;
}) {
  const styles = {
    primary: "bg-sapphire-700 text-white hover:bg-sapphire-800 shadow-sm",
    secondary: "border border-silver-200 bg-surface text-slate-700 hover:bg-silver-100 shadow-sm",
    ghost: "text-sapphire-700 hover:bg-sapphire-50",
  }[tone];
  return (
    <button type={type} onClick={onClick} disabled={disabled}
      className={`inline-flex items-center justify-center gap-1.5 rounded-lg px-3 py-1.5 text-sm font-medium transition disabled:cursor-not-allowed disabled:opacity-50 ${styles} ${className}`}>
      {children}
    </button>
  );
}

export function Empty({ title, body }: { title: string; body?: string }) {
  return (
    <div className="rounded-xl border border-dashed border-silver-300 bg-surface/60 px-6 py-12 text-center">
      <p className="text-sm font-semibold text-slate-700">{title}</p>
      {body && <p className="mt-1 text-sm text-slate-500">{body}</p>}
    </div>
  );
}

export function ErrorNote({ message }: { message: string | null }) {
  if (!message) return null;
  return <p role="alert" className="rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-sm text-rose-700">{message}</p>;
}

export function Stat({ label, value, hint, tone }: { label: string; value: React.ReactNode; hint?: string; tone?: Tone }) {
  return (
    <div className="rounded-lg border border-silver-200 bg-canvas/60 px-3 py-2.5">
      <p className="text-[11px] font-medium uppercase tracking-wide text-slate-500">{label}</p>
      <p className={`mt-0.5 text-lg font-semibold tabular-nums ${tone ? TONES[tone].split(" ").pop() : "text-slate-900"}`}>{value}</p>
      {hint && <p className="text-[11px] text-slate-500">{hint}</p>}
    </div>
  );
}
