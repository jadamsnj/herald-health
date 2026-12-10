"use client";

import React from "react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import {
  Activity,
  ListChecks,
  Radar,
  Users,
  BellRing,
  Calendar,
  CalendarClock,
  Inbox,
  Settings,
  Columns2,
  Eye,
  FileSpreadsheet,
  ShieldCheck,
  SlidersHorizontal,
  ClipboardList,
  PieChart,
  HelpCircle,
  Sparkles,
  FlaskConical,
  MessagesSquare,
  ChevronDown,
  Smartphone,
} from "lucide-react";
import { BackendConnectionState } from "@/lib/api";
import { NotificationBell } from "./NotificationBell";
import { useBranding } from "@/lib/useBranding";

interface TopCommandBarProps {
  reportDate?: string;
  onReportDateChange?: (next: string) => void;
  splitEhrMode?: boolean;
  onToggleSplitEhr?: () => void;
  onOpenVisitShare?: () => void;
  onOpenShiftHandoff?: () => void;
  backend?: BackendConnectionState;
}

export function TopCommandBar({
  reportDate,
  onReportDateChange,
  splitEhrMode = false,
  onToggleSplitEhr,
  onOpenVisitShare,
  onOpenShiftHandoff,
  backend,
}: TopCommandBarProps) {
  const pathname = usePathname();
  const { name: clinicName } = useBranding("Clinic workspace");

  // Daily work up front; everything else under More, so the bar fits on one line.
  const navItems = [
    { href: "/", label: "Worklist", icon: Activity },
    { href: "/patients", label: "Patients", icon: Users },
    { href: "/next-steps", label: "Next steps", icon: Sparkles },
    { href: "/alerts", label: "BP Alerts", icon: BellRing },
    { href: "/tasks", label: "Tasks", icon: ListChecks },
    { href: "/inbox", label: "Inbox", icon: Inbox },
    { href: "/schedule", label: "Schedule", icon: CalendarClock },
  ];
  const moreItems = [
    { href: "/signals", label: "Signals", icon: Radar },
    { href: "/assessments", label: "Assessments", icon: ClipboardList },
    { href: "/lab-inbox", label: "Lab inbox", icon: FlaskConical },
    { href: "/cohort", label: "Cohorts", icon: PieChart },
    { href: "/study", label: "Study", icon: FlaskConical },
    { href: "/commons", label: "Commons", icon: MessagesSquare },
    { href: "/operations", label: "Connections", icon: SlidersHorizontal },
    { href: "/device-test", label: "Device test", icon: Smartphone },
    { href: "/settings", label: "Settings", icon: Settings },
    { href: "/admin", label: "Admin", icon: ShieldCheck },
    { href: "/help", label: "Help", icon: HelpCircle },
  ];
  const moreActive = moreItems.find((i) => pathname.startsWith(i.href));


  return (
    <header className="sticky top-0 z-30 border-b border-silver-200 bg-surface/95 backdrop-blur print:hidden">
      <div className="mx-auto flex max-w-[1680px] flex-wrap items-center justify-between gap-3 px-4 py-2.5">
        {/* Brand + Live Status */}
        <div className="flex items-center gap-4">
          <Link href="/" className="flex items-center gap-2.5">
            <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-sapphire-700 text-white shadow-sm">
              <ShieldCheck className="h-4 w-4" />
            </div>
            <div>
              <div className="flex items-center gap-2">
                <span className="text-sm font-semibold tracking-tight text-slate-900">
                  Herald Health
                </span>
              </div>
              <p className="text-[11px] text-slate-500">
                {clinicName}
              </p>
            </div>
          </Link>

          <nav className="hidden items-center gap-1 rounded-lg border border-silver-200 bg-canvas p-1 md:flex">
            {navItems.map((item) => {
              const Icon = item.icon;
              const active = item.href === "/" ? pathname === "/" : item.href === "/patients" ? pathname.startsWith("/patient") : pathname.startsWith(item.href);
              return (
                <Link
                  key={item.href}
                  href={item.href}
                  className={`flex items-center gap-1.5 whitespace-nowrap rounded-md px-2.5 py-1.5 text-xs font-medium transition ${
                    active
                      ? "bg-surface text-sapphire-700 shadow-sm ring-1 ring-silver-200"
                      : "text-slate-600 hover:bg-white/70 hover:text-slate-900"
                  }`}
                >
                  <Icon className="h-3.5 w-3.5" />
                  {item.label}
                </Link>
              );
            })}
            <details className="relative">
              <summary className={`flex cursor-pointer list-none items-center gap-1.5 whitespace-nowrap rounded-md px-2.5 py-1.5 text-xs font-medium ${
                moreActive ? "bg-surface text-sapphire-700 shadow-sm ring-1 ring-silver-200" : "text-slate-600 hover:bg-white/70 hover:text-slate-900"}`}>
                {moreActive ? moreActive.label : "More"} <ChevronDown className="h-3.5 w-3.5" />
              </summary>
              <div className="absolute left-0 top-full z-40 mt-1 w-48 rounded-lg border border-silver-200 bg-surface p-1 shadow-lg">
                {moreItems.map((item) => {
                  const Icon = item.icon;
                  return (
                    <Link key={item.href} href={item.href}
                      className={`flex items-center gap-2 rounded-md px-2.5 py-1.5 text-sm ${pathname.startsWith(item.href) ? "bg-sapphire-50 text-sapphire-800" : "text-slate-700 hover:bg-silver-100"}`}>
                      <Icon className="h-3.5 w-3.5" /> {item.label}
                    </Link>
                  );
                })}
              </div>
            </details>
          </nav>
        </div>

        {/* Right Controls: Date, Split-Screen EHR, Visit Share, Handoff */}
        <div className="flex flex-wrap items-center gap-2">
          {backend && (
            <span
              title={`API Target: ${backend.origin}`}
              className={`hidden items-center gap-1.5 rounded-full border px-2.5 py-1 text-[11px] font-medium xl:inline-flex ${
                backend.connected
                  ? "border-emerald-200 bg-emerald-50 text-emerald-800"
                  : "border-silver-200 bg-silver-100 text-slate-600"
              }`}
            >
              <span
                className={`h-1.5 w-1.5 rounded-full ${
                  backend.connected ? "bg-emerald-500" : "bg-sapphire-600"
                }`}
              />
              {backend.modeLabel}
            </span>
          )}

          <NotificationBell />

          {reportDate !== undefined && onReportDateChange && (
          <label className="flex items-center gap-1.5 rounded-lg border border-silver-200 bg-surface px-2.5 py-1 text-xs text-slate-700 shadow-sm">
            <Calendar className="h-3.5 w-3.5 text-sapphire-700" />
            <span className="hidden text-[11px] font-medium text-slate-500 sm:inline">
              Report Date
            </span>
            <input
              type="date"
              value={reportDate}
              onChange={(e) => onReportDateChange(e.target.value)}
              className="bg-transparent font-mono text-xs font-semibold text-slate-900 focus:outline-none"
            />
          </label>
          )}

          {onToggleSplitEhr && (
            <button
              type="button"
              onClick={onToggleSplitEhr}
              className={`flex items-center gap-1.5 rounded-lg border px-2.5 py-1.5 text-xs font-medium transition ${
                splitEhrMode
                  ? "border-sapphire-700 bg-sapphire-700 text-white shadow-sm"
                  : "border-silver-200 bg-surface text-slate-700 hover:bg-silver-100"
              }`}
              title="Condense layout to 50% monitor width alongside Epic or Athenahealth (Shortcut: S)"
            >
              <Columns2 className="h-3.5 w-3.5" />
              <span>{splitEhrMode ? "Exit EHR Split" : "EHR Split Mode"}</span>
              <kbd
                className={`rounded px-1 font-mono text-[10px] ${
                  splitEhrMode
                    ? "bg-sapphire-800 text-sapphire-100"
                    : "border border-silver-200 bg-canvas text-slate-500"
                }`}
              >
                S
              </kbd>
            </button>
          )}

          {onOpenVisitShare && (
            <button
              type="button"
              onClick={onOpenVisitShare}
              className="flex items-center gap-1.5 rounded-lg border border-sapphire-200 bg-sapphire-50 px-2.5 py-1.5 text-xs font-semibold text-sapphire-700 transition hover:bg-sapphire-100"
              title="Open privacy-safe Exam-Room screen for the patient (Shortcut: V)"
            >
              <Eye className="h-3.5 w-3.5" />
              <span>Visit Share</span>
              <kbd className="rounded border border-sapphire-200 bg-white px-1 font-mono text-[10px] text-sapphire-700">
                V
              </kbd>
            </button>
          )}

          {onOpenShiftHandoff && (
            <button
              type="button"
              onClick={onOpenShiftHandoff}
              className="rounded-lg border border-silver-200 bg-surface px-2.5 py-1.5 text-xs font-medium text-slate-700 transition hover:bg-silver-100"
            >
              I-PASS Handoff
            </button>
          )}
        </div>
      </div>
    </header>
  );
}
