"use client";

import React, { useCallback, useEffect, useRef, useState } from "react";
import { Bell, CheckCheck } from "lucide-react";
import { ClinicianNotice, fmtDateTime, getNotifications, markNotificationRead } from "@/lib/herald";

const KIND_STYLE: Record<string, string> = {
  bp_urgent: "bg-rose-600",
  bp_trend: "bg-amber-500",
  bp_trend_reminder: "bg-amber-400",
  patient_message: "bg-sapphire-600",
  worklist: "bg-emerald-600",
  metric_rule: "bg-amber-500",
  task_due: "bg-slate-500",
};

/** In-app notifications: 7 AM worklist, BP alerts and patient messages. Polls every 60 seconds. */
export function NotificationBell() {
  const [open, setOpen] = useState(false);
  const [items, setItems] = useState<ClinicianNotice[]>([]);
  const [unread, setUnread] = useState(0);
  const [offline, setOffline] = useState(false);
  const panel = useRef<HTMLDivElement>(null);

  const load = useCallback(async () => {
    try {
      const data = await getNotifications();
      setItems(data.notifications);
      setUnread(data.unread);
      setOffline(false);
    } catch {
      setOffline(true);
    }
  }, []);

  useEffect(() => {
    load();
    const timer = setInterval(load, 60_000);
    return () => clearInterval(timer);
  }, [load]);

  useEffect(() => {
    const close = (event: MouseEvent) => {
      if (panel.current && !panel.current.contains(event.target as Node)) setOpen(false);
    };
    document.addEventListener("mousedown", close);
    return () => document.removeEventListener("mousedown", close);
  }, []);

  const openItem = async (item: ClinicianNotice) => {
    if (!item.read_at) {
      await markNotificationRead(item.id).catch(() => undefined);
      load();
    }
    const url = new URL(item.link, window.location.origin);
    const pid = url.hash.split("/")[1];
    if (item.kind === "task_due") { window.location.href = "/tasks"; return; }
    if (item.kind.startsWith("assessment_")) { window.location.href = pid ? `/patient?id=${encodeURIComponent(pid)}&tab=assessments` : "/assessments"; return; }
    if (item.kind === "lab_result") { window.location.href = url.pathname + url.search; return; }
    if (item.kind === "metric_rule") { window.location.href = pid ? `/patient?id=${encodeURIComponent(pid)}` : "/signals"; return; }
    const target = item.kind.startsWith("bp_") ? "/alerts" : item.kind === "patient_message" ? "/inbox" : "/";
    window.location.href = pid && target !== "/" ? `${target}?patient=${encodeURIComponent(pid)}` : target;
  };

  const markAll = async () => {
    await Promise.all(items.filter((i) => !i.read_at).map((i) => markNotificationRead(i.id).catch(() => undefined)));
    load();
  };

  return (
    <div className="relative" ref={panel}>
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        aria-label={`Notifications${unread ? `, ${unread} unread` : ""}`}
        className="relative flex h-8 w-8 items-center justify-center rounded-lg border border-silver-200 bg-surface text-slate-700 shadow-sm transition hover:bg-silver-100"
      >
        <Bell className="h-4 w-4" />
        {unread > 0 && (
          <span className="absolute -right-1 -top-1 flex h-4 min-w-4 items-center justify-center rounded-full bg-rose-600 px-1 text-[10px] font-semibold text-white">
            {unread > 9 ? "9+" : unread}
          </span>
        )}
      </button>
      {open && (
        <div className="absolute right-0 z-40 mt-2 w-96 overflow-hidden rounded-xl border border-silver-200 bg-surface shadow-xl">
          <div className="flex items-center justify-between border-b border-silver-200 px-4 py-2.5">
            <span className="text-sm font-semibold text-slate-900">Notifications</span>
            {unread > 0 && (
              <button type="button" onClick={markAll} className="flex items-center gap-1 text-xs font-medium text-sapphire-700 hover:underline">
                <CheckCheck className="h-3.5 w-3.5" /> Mark all read
              </button>
            )}
          </div>
          <ul className="max-h-[420px] divide-y divide-silver-100 overflow-y-auto">
            {offline && <li className="px-4 py-6 text-center text-sm text-slate-500">Notifications are unavailable right now.</li>}
            {!offline && items.length === 0 && <li className="px-4 py-6 text-center text-sm text-slate-500">You are all caught up.</li>}
            {items.map((item) => (
              <li key={item.id}>
                <button type="button" onClick={() => openItem(item)}
                  className={`flex w-full gap-3 px-4 py-3 text-left transition hover:bg-canvas ${item.read_at ? "" : "bg-sapphire-50/40"}`}>
                  <span className={`mt-1.5 h-2 w-2 shrink-0 rounded-full ${KIND_STYLE[item.kind] || "bg-slate-400"}`} />
                  <span className="min-w-0 flex-1">
                    <span className={`block text-sm ${item.read_at ? "text-slate-700" : "font-semibold text-slate-900"}`}>{item.title}</span>
                    <span className="mt-0.5 line-clamp-2 block text-xs text-slate-500">{item.body}</span>
                    <span className="mt-1 block text-[11px] text-slate-400">{fmtDateTime(item.created_at)}</span>
                  </span>
                </button>
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}
