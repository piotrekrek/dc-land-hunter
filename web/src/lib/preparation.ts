import { DEFAULT_CONNECTION_RULES } from "@/lib/connectionCost";
import type { SiteDetail } from "@/lib/sites";

export type Basis = Pick<SiteDetail, "area_ha" | "project_mw" | "it_mw">;

export const fields = {
  land: "Cena zakupu (zł/m²)",
  station: "Stacja i przyłączenie poza trasą (zł)",
  road: "Dojazd (zł)",
  fibre: "Światłowód (zł)",
  works: "Roboty ziemne i rozbiórki (zł)",
  other: "Pozostałe koszty bezzwrotne (zł)",
  line: "Trasa linii napowietrznej (km)",
  cable: "Trasa kabla aluminiowego (km)",
};

export type Draft = Partial<Record<keyof typeof fields, string>>;
export const keys = Object.keys(fields) as (keyof Draft)[];

// Blank = unknown. Only an explicit zero rules out a cost.
export function amount(input: string | undefined): number | null {
  const raw = input?.trim();
  if (!raw || !/^(?:\d+|\d{1,3}(?:[ \u00a0\u202f]\d{3})+)(?:[,.]\d+)?$/.test(raw)) return null;
  const n = Number(raw.replace(/\s/g, "").replace(",", "."));
  return Number.isFinite(n) && n <= Number.MAX_SAFE_INTEGER ? n : null;
}

export function estimate(site: Basis, draft: Draft, route: "line" | "cable") {
  const rate = route === "line" ? DEFAULT_CONNECTION_RULES.linePlnPerKm : DEFAULT_CONNECTION_RULES.cablePlnPerKm;
  const area = site.area_ha;
  const required = keys.filter((k) => k !== (route === "line" ? "cable" : "line"));
  const missing: string[] = [];
  let sum: number | null = null;
  for (const key of required) {
    const n = amount(draft[key]);
    const factor = key === "land" ? area * 10_000 : key === route ? rate : 1;
    if (n === null || !Number.isFinite(factor) || factor <= 0) {
      missing.push(fields[key]);
      continue;
    }
    sum = (sum ?? 0) + n * factor;
  }
  const overflow = sum !== null && sum > Number.MAX_SAFE_INTEGER;
  const total = overflow ? null : sum;
  function per(mw: number) {
    if (missing.length || total === null || !Number.isFinite(mw) || mw <= 0) return null;
    return total / mw <= Number.MAX_SAFE_INTEGER ? total / mw : null;
  }
  return { rate, total, missing, overflow, perGrid: per(site.project_mw), perIT: per(site.it_mw) };
}
