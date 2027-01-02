import type { ProfileVerdict } from "@/api/client";
import { formatHa, formatMW, formatNumber } from "@/lib/format";
import type { SiteDetail } from "@/lib/sites";

/** The deciding reason of a profile: a blocker, a red flag, what blocks the answer, the best sign. */
export function headline(p: ProfileVerdict): string {
  const blocker = p.blockers[0];
  if (blocker) return blocker.text_pl;
  const flag = p.red_flags[0];
  if (flag) return `Czerwona flaga: ${flag.text_pl}`;
  const open = p.to_check.find((c) => c.blocking);
  if (open) return open.text_pl;
  const positive = p.positives[0];
  if (positive) return positive.text_pl;
  return "Brak rozstrzygających danych.";
}

/** The headline in a few words for the profile table, where the box above it already tells the whole story. */
export function shortHeadline(p: ProfileVerdict): string {
  const open = p.category === "manual" ? p.to_check.find((c) => c.blocking) : undefined;
  if (open?.key === "built_up") return "zależy od tego, czy zakład działa";
  if (open?.key === "clear_area") return "zależy od tego, czy części terenu da się połączyć";
  if (open?.key.startsWith("zoning")) return "zależy od przeznaczenia terenu";
  // A "Warunkowo" without a red flag leads with its caveat, not with its best sign.
  if (p.category === "yellow" && p.red_flags.length === 0) {
    const buildings = p.to_check.find((c) => c.key === "built_up");
    if (buildings) return buildings.text_pl;
  }
  return headline(p);
}

export interface FreeLand {
  /** Hectares of the largest piece clear of buildings, and the power that fits on it. */
  ha: number;
  mw: number;
  /** Share of the site under buildings, 0–100. */
  builtPct: number;
  /** The target project does not fit without taking buildings down. */
  tooSmall: boolean;
}

/** The land left between the buildings, or null when the site is empty or was never compared with the buildings map. */
export function freeLand(site: Pick<SiteDetail, "features" | "area_ha" | "estimated_mw" | "project_mw">): FreeLand | null {
  const builtPct = site.features.built_up_pct?.value;
  const ha = site.features.built_free_ha?.value;
  if (typeof builtPct !== "number" || typeof ha !== "number" || builtPct <= 0 || site.area_ha <= 0) return null;
  // The site's own MW per hectare: the density differs near Warsaw.
  // Rounded down, so the card never promises more than fits.
  const mw = Math.floor((ha * site.estimated_mw) / site.area_ha);
  return { ha, mw, builtPct, tooSmall: mw < Math.round(site.project_mw) };
}

export interface Decision {
  tone: "bad" | "warn" | "ok";
  title: string;
  text: string;
}

const sentence = (text: string) => {
  const whole = text.charAt(0).toUpperCase() + text.slice(1);
  return /[.!?]$/.test(whole) ? whole : `${whole}.`;
};

/** What decides whether to spend more time on this site, for the box under the title. Null for a site without profiles. */
export function decision(site: SiteDetail): Decision | null {
  if (site.excluded) {
    return {
      tone: "bad",
      title: "Lokalizacja wykluczona z listy",
      text: site.exclusions.filter((e) => e.mode === "exclude").map((e) => sentence(e.reason_pl)).join(" ") || "Nie spełnia warunku koniecznego.",
    };
  }
  const alive = [site.profiles?.built, site.profiles?.container, site.profiles?.pse100].filter((p) => p !== undefined);
  if (alive.length === 0) return null;
  // The most hopeful profile speaks for the site: it is worth a call as long as one profile is open.
  const best = (["green", "yellow", "manual", "red"] as const).flatMap((c) => alive.filter((p) => p.category === c))[0]!;
  const blocking = best.category === "manual" ? best.to_check.find((c) => c.blocking) : undefined;
  const free = freeLand(site);
  if (blocking?.key === "built_up" && free) {
    const instead = free.tooSmall ? ` Bez rozbiórki to ok. ${formatMW(free.mw)} zamiast ${formatMW(Math.round(site.project_mw))}.` : "";
    return {
      tone: "warn",
      title: "Najpierw sprawdź, czy zakład na działce działa",
      text: `Budynki zajmują ${free.builtPct < 1 ? "mniej niż 1" : formatNumber(free.builtPct, 0)}% terenu, a największa wolna część ma ${formatHa(free.ha)}.${instead}`,
    };
  }
  if (blocking) {
    const zoning = blocking.key.startsWith("zoning");
    return { tone: "warn", title: zoning ? "Najpierw sprawdź przeznaczenie terenu" : "Najpierw wyjaśnij brakującą informację", text: sentence(blocking.text_pl) };
  }
  if (best.category === "red") return { tone: "bad", title: "Odpada w każdym profilu", text: sentence(headline(best)) };
  if (best.category === "green") return { tone: "ok", title: "Warto zająć się tą lokalizacją", text: sentence(best.positives.map((p) => p.text_pl).join(", ") || headline(best)) };
  // Yellow: a red flag if there is one, else the buildings, else the reason the profile leads with.
  const buildings = best.red_flags.length === 0 ? best.to_check.find((c) => c.key === "built_up") : undefined;
  return { tone: "warn", title: "Warto warunkowo", text: sentence(buildings?.text_pl ?? headline(best)) };
}
