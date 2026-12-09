"use client";

import { useEffect, useState } from "react";
import { Branding, getBranding } from "@/lib/herald";

let cached: Promise<Branding | null> | null = null;

/** The clinic's name and colour from its own network, with the build-time name as a fallback. */
export function useBranding(fallback: string) {
  const [brand, setBrand] = useState<Branding | null>(null);
  useEffect(() => {
    cached = cached ?? getBranding().catch(() => null);
    cached.then(setBrand);
  }, []);
  return { name: brand?.provisioned ? brand.display_name : (process.env.NEXT_PUBLIC_CLINIC_NAME || fallback), brand };
}
