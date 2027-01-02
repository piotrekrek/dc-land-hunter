import { describe, expect, it } from "vitest";

import type { ProfileVerdict } from "@/api/client";
import type { SiteDetail } from "@/lib/sites";

import { decision, freeLand, shortHeadline } from "./verdict";

const fact = (value: number) => ({ value, source_id: "bdot10k", as_of: null, confidence: "verified" as const });
const profile = (category: ProfileVerdict["category"], patch: Partial<ProfileVerdict> = {}): ProfileVerdict => ({
  profile: "built", category, score: 50, blockers: [], to_check: [], positives: [], red_flags: [], ...patch,
});
const reason = (text_pl: string) => ({ key: "x", text_pl, source_id: null, as_of: null });
const site = (patch: Partial<SiteDetail> = {}) =>
  ({ area_ha: 20, estimated_mw: 120, project_mw: 60, excluded: false, exclusions: [], features: {}, profiles: null, ...patch }) as SiteDetail;

describe("freeLand", () => {
  it("uses the site's own density and rounds the power down", () => {
    const features = { built_up_pct: fact(15), built_free_ha: fact(2.49) };
    expect(freeLand(site({ features }))).toEqual({ ha: 2.49, mw: 14, builtPct: 15, tooSmall: true });
    expect(freeLand(site({ features, estimated_mw: 240 }))?.mw).toBe(29);
  });

  it("does not call the free land too small when the project fits on it", () => {
    expect(freeLand(site({ features: { built_up_pct: fact(1), built_free_ha: fact(12) } }))?.tooSmall).toBe(false);
  });

  it("is null for an empty site and for one never compared with the buildings map", () => {
    expect(freeLand(site({ features: { built_up_pct: fact(0), built_free_ha: fact(20) } }))).toBeNull();
    expect(freeLand(site())).toBeNull();
  });
});

describe("decision", () => {
  it("says nothing for a site stored before profiles", () => expect(decision(site())).toBeNull());

  it("lets the most hopeful profile speak, and rejects only when all are rejected", () => {
    const red = profile("red", { blockers: [reason("strefa zalewowa")] });
    const green = profile("green", { positives: [reason("MPZP z funkcją produkcyjną")] });
    expect(decision(site({ profiles: { built: red, container: green } }))).toEqual({
      tone: "ok", title: "Warto zająć się tą lokalizacją", text: "MPZP z funkcją produkcyjną.",
    });
    expect(decision(site({ profiles: { built: red, container: red } }))).toMatchObject({ tone: "bad", text: "Strefa zalewowa." });
  });

  it("never reads clean when a red flag fired", () => {
    const yellow = profile("yellow", { red_flags: [reason("domy 100 m od terenu")], positives: [reason("plan")] });
    expect(decision(site({ profiles: { built: yellow } }))).toMatchObject({ tone: "warn", text: "Czerwona flaga: domy 100 m od terenu." });
  });

  it("asks for the plan when the zoning decides", () => {
    const manual = profile("manual", { to_check: [{ key: "zoning_frozen", text_pl: "gmina nie ma planu", blocking: true }] });
    expect(decision(site({ profiles: { built: manual } }))).toMatchObject({ title: "Najpierw sprawdź przeznaczenie terenu" });
  });
});

describe("shortHeadline", () => {
  const positives = [reason("droga publiczna przy działce (0 m)")];
  const to_check = [{ key: "built_up", text_pl: "Na terenie stoją budynki (4% powierzchni)", blocking: false }];

  it("names the buildings of a conditional site instead of its best sign", () => {
    expect(shortHeadline(profile("yellow", { positives, to_check }))).toBe("Na terenie stoją budynki (4% powierzchni)");
  });

  it("still puts a red flag first, and keeps the best sign of a green site", () => {
    expect(shortHeadline(profile("yellow", { positives, to_check, red_flags: [reason("las")] }))).toBe("Czerwona flaga: las");
    expect(shortHeadline(profile("green", { positives, to_check }))).toBe("droga publiczna przy działce (0 m)");
  });
});

it("does not claim buildings are present when the survey is missing", () => {
  const unknown = { key: "built_up", text_pl: "Brak danych: zabudowy terenu", blocking: false };
  expect(shortHeadline(profile("yellow", { to_check: [unknown] }))).toContain("Brak danych");
});
