import { describe, expect, it } from "vitest";

import type { ProfileVerdict } from "@/api/client";

import { checkGroups, GENERIC_WHO_TO_ASK, toCheck, WHO_TO_ASK } from "./toCheck";

const item = (key: string, points: number, upside: number, confidence: "verified" | "estimated" | "missing" = "missing") => ({
  key,
  label_pl: key,
  points,
  upside_points: upside,
  confidence,
});

describe("toCheck", () => {
  it("lists only items without data, the biggest gain first", () => {
    const list = toCheck([
      item("land_size", 30, 35, "verified"),
      item("conn_city", 0, 5),
      item("zoning", 10, 25),
      item("pen_gas", 0, 0),
    ]);
    expect(list.map((e) => e.key)).toEqual(["zoning", "conn_city", "pen_gas"]);
    expect(list.map((e) => e.gain)).toEqual([15, 5, 0]);
  });

  it("never shows a negative gain", () => {
    expect(toCheck([item("pen_gas", 0, -3)])[0]?.gain).toBe(0);
  });

  it("says who to ask, with a generic line for an unknown key", () => {
    const [known, unknown] = toCheck([item("zoning", 0, 5), item("brand_new", 0, 1)]);
    expect(known?.who).toBe(WHO_TO_ASK.zoning);
    expect(unknown?.who).toBe(GENERIC_WHO_TO_ASK);
  });

  it("lists a fired mineral deposit penalty with the points it costs", () => {
    const list = toCheck([item("pen_mineral_deposit", -8, 0, "verified"), item("pen_gas", 0, 0, "verified")]);
    expect(list.map((e) => e.key)).toEqual(["pen_mineral_deposit"]);
    expect(list[0]?.gain).toBe(8);
    expect(list[0]?.who).toBe(WHO_TO_ASK.pen_mineral_deposit);
  });

  it("is empty when nothing is missing", () => {
    expect(toCheck([item("zoning", 20, 20, "verified")])).toEqual([]);
  });
});

describe("checkGroups", () => {
  const profile = (category: ProfileVerdict["category"], to_check: ProfileVerdict["to_check"]): ProfileVerdict => ({
    profile: "built", category, score: 50, blockers: [], to_check, positives: [], red_flags: [],
  });

  it("merges the score items and the profiles' checks without repeating one", () => {
    const groups = checkGroups([item("zoning", 0, 5), item("bonus_env", 0, 3)], {
      built: profile("manual", [
        { key: "title", text_pl: "Tytuł", blocking: false },
        { key: "zoning_frozen", text_pl: "Brak planu", blocking: true },
      ]),
      container: profile("yellow", [{ key: "title", text_pl: "Tytuł", blocking: false }]),
    });
    expect(groups.map((g) => [g.id, g.entries.map((e) => e.key)])).toEqual([
      ["deciding", ["zoning"]],
      ["owner", ["title"]],
      ["gmina", ["bonus_env"]],
    ]);
  });

  it("leaves out the checks of a rejected profile", () => {
    expect(checkGroups([], { pse100: profile("red", [{ key: "pse_capacity", text_pl: "Moc", blocking: false }]) })).toEqual([]);
  });

  it("shows a check it does not know with the profile's own text", () => {
    const [group] = checkGroups([], { built: profile("yellow", [{ key: "forest", text_pl: "las: 2 ha", blocking: false }]) });
    expect(group).toMatchObject({ id: "office", entries: [{ label: "las: 2 ha", who: GENERIC_WHO_TO_ASK }] });
  });
});
