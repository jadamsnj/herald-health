"use client";

import React, { useEffect, useState } from "react";
import Link from "next/link";
import { PATIENT_FAQ } from "@/lib/faq";
import { Lang, savedLang } from "@/lib/portalText";
import { useBranding } from "@/lib/useBranding";

/** Patient help page: large type, plain words, English or Spanish. */
export default function PatientHelp() {
  const [lang, setLang] = useState<Lang>("en");
  const { name: clinicName } = useBranding("Your clinic");
  useEffect(() => { setLang(savedLang() || (navigator.language?.toLowerCase().startsWith("es") ? "es" : "en")); }, []);
  const support = process.env.NEXT_PUBLIC_HERALD_SUPPORT_CONTACT;
  const es = lang === "es";
  return (
    <div className="min-h-screen bg-canvas">
      <header className="border-b border-silver-200 bg-surface">
        <div className="mx-auto flex max-w-3xl items-center justify-between px-4 py-3">
          <Link href="/portal" className="text-base font-medium text-sapphire-700 hover:underline">{es ? "← Volver a mi portal" : "← Back to my portal"}</Link>
          <button type="button" onClick={() => { const n = es ? "en" : "es"; setLang(n); window.localStorage.setItem("herald_lang", n); }}
            className="min-h-[40px] rounded-lg border-2 border-sapphire-700 px-3 text-base font-semibold text-sapphire-800">{es ? "English" : "Español"}</button>
        </div>
      </header>
      <main className="mx-auto max-w-3xl space-y-6 px-4 py-6">
        <h1 className="font-serif text-3xl text-slate-900">{es ? "Preguntas frecuentes" : "Questions and answers"}</h1>
        <p role="note" className="rounded-2xl border-2 border-rose-200 bg-rose-50 p-4 text-lg text-rose-900">
          {es ? "Si tiene dolor de pecho, dificultad para respirar, debilidad o dificultad para hablar, llame al 911."
              : "If you have chest pain, trouble breathing, weakness, or trouble speaking, call 911."}
        </p>
        {PATIENT_FAQ[lang].map((section) => (
          <section key={section.title}>
            <h2 className="mb-2 text-xl font-semibold text-slate-900">{section.title}</h2>
            <div className="space-y-2">
              {section.items.map((item) => (
                <details key={item.q} className="rounded-xl border border-silver-200 bg-surface p-4">
                  <summary className="cursor-pointer text-lg font-medium text-slate-900">{item.q}</summary>
                  <p className="mt-2 text-lg leading-relaxed text-slate-700">{item.a}</p>
                </details>
              ))}
            </div>
          </section>
        ))}
        <p className="text-lg text-slate-700">
          {es ? `¿Preguntas sobre su salud? Escriba a su equipo de salud en ${clinicName}. ¿Problemas con la aplicación o el aparato? Llame a su clínica`
              : `Questions about your health? Message your care team at ${clinicName}. Trouble with the app or a device? Call your clinic`}
          {support ? (es ? ` o comuníquese con el equipo de apoyo de Herald: ${support}.` : ` or contact Herald support: ${support}.`) : "."}
        </p>
      </main>
    </div>
  );
}
