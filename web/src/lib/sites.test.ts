import { describe, expect, it } from "vitest";

import { DEFAULT_FILTERS, clearFilters, countActiveFilters, describeFilters, focusFromParams, parseFilters, parseNodeKm, placeLine, resultCount, siteGroup, toParams, uniqueBySiteId } from "./sites";

describe("countActiveFilters", () => {
  it("counts the filters behind the button, not sort or profile", () => {
    expect(countActiveFilters(DEFAULT_FILTERS)).toBe(0);
    expect(countActiveFilters({ ...DEFAULT_FILTERS, sort: "area", profile: "built" })).toBe(0);
    expect(countActiveFilters({ ...DEFAULT_FILTERS, group: "red" })).toBe(0);
    expect(countActiveFilters({ ...DEFAULT_FILTERS, minMw: 100, maxNodeKm: 12.5, largeCampus: true })).toBe(3);
  });

  it("counts a powiat and the voivodeship it lies in as one", () => {
    expect(countActiveFilters(parseFilters(new URLSearchParams("powiat=1421")))).toBe(1);
  });
});

describe("filter summary and reset", () => {
  it("is empty for the defaults, whatever the sort order and the profile", () => {
    expect(describeFilters(DEFAULT_FILTERS)).toBe("");
    expect(describeFilters({ ...DEFAULT_FILTERS, sort: "area", profile: "pse100" })).toBe("");
  });

  it("names a non-default minimum area, which an old link can still set", () => {
    expect(describeFilters({ ...DEFAULT_FILTERS, minMw: 100, minHa: 20 })).toBe("od 100 MW, powierzchnia od 20 ha");
    expect(describeFilters({ ...DEFAULT_FILTERS, minMw: 0, minHa: 5, includeExcluded: true })).toBe(
      "moc dowolna, powierzchnia od 5 ha, z wykluczonymi",
    );
  });

  it("names the picked area once its name is known", () => {
    const filters = { ...DEFAULT_FILTERS, voivodeship: "30" };
    expect(describeFilters(filters)).toBe("wybrane województwo");
    expect(describeFilters(filters, "wielkopolskie")).toBe("wielkopolskie");
    expect(describeFilters({ ...filters, powiat: "3021" })).toBe("wybrany powiat");
  });

  it("clears every filter but keeps the profile and the sort order", () => {
    const filters = { ...DEFAULT_FILTERS, sort: "area" as const, profile: "built" as const, group: "manual" as const, voivodeship: "30", minMw: 100 };
    expect(clearFilters(filters)).toEqual({ ...DEFAULT_FILTERS, sort: "area", profile: "built", group: "manual" });
  });
});

describe("resultCount", () => {
  it("follows the Polish plural rules", () => {
    expect([0, 1, 2, 5, 12, 22, 112, 4535].map(resultCount)).toEqual([
      "0 wyników",
      "1 wynik",
      "2 wyniki",
      "5 wyników",
      "12 wyników",
      "22 wyniki",
      "112 wyników",
      "4535 wyników",
    ]);
  });
});

describe("uniqueBySiteId", () => {
  it("keeps the first row of each site and the order of the rest", () => {
    const rows = [{ site_id: "a", n: 1 }, { site_id: "b", n: 2 }, { site_id: "a", n: 3 }, { site_id: "c", n: 4 }];
    expect(uniqueBySiteId(rows)).toEqual([
      { site_id: "a", n: 1 },
      { site_id: "b", n: 2 },
      { site_id: "c", n: 4 },
    ]);
  });
});

describe("site filters in the URL", () => {
  it("starts from the brief's 60 MW with the area filter off (5 ha sites near Warsaw) when the URL is clean", () => {
    expect(DEFAULT_FILTERS.minHa).toBe(0);
    expect(parseFilters(new URLSearchParams())).toEqual(DEFAULT_FILTERS);
    expect(toParams(DEFAULT_FILTERS).toString()).toBe("");
  });

  it("round-trips a non-default filter state", () => {
    const filters = { sort: "area" as const, minMw: 150, minHa: 10, includeExcluded: true, voivodeship: "", powiat: "" };
    const params = toParams({ ...DEFAULT_FILTERS, ...filters });
    expect(params.toString()).toBe("sort=area&minMw=150&minHa=10&excluded=1");
    expect(parseFilters(params)).toEqual({ ...DEFAULT_FILTERS, ...filters });
  });

  it("keeps the grid badge, large campus and split filters in the URL and ignores a badge it does not offer", () => {
    const filters = { ...DEFAULT_FILTERS, gridBadge: "Bliskość sieci" as const, largeCampus: true, splitSuggested: true };
    const params = toParams(filters);
    expect(parseFilters(params)).toEqual(filters);
    expect(params.get("kampus")).toBe("1");
    expect(parseFilters(new URLSearchParams("siec=Brak+danych")).gridBadge).toBe("");
    expect(describeFilters(filters)).toContain("duży kampus");
  });

  it("keeps the frozen-gmina filter in the URL and says so in the summary", () => {
    const filters = { ...DEFAULT_FILTERS, frozenGmina: true };
    const params = toParams(filters);
    expect(params.get("zamrozone")).toBe("1");
    expect(parseFilters(params)).toEqual(filters);
    expect(describeFilters(filters)).toContain("gmina bez planu ogólnego");
  });

  it("keeps the PSE node distance in the URL and names it with a Polish comma", () => {
    const filters = { ...DEFAULT_FILTERS, maxNodeKm: 12.5 };
    const params = toParams(filters);
    expect(params.get("wezel")).toBe("12.5");
    expect(parseFilters(params)).toEqual(filters);
    expect(describeFilters(filters)).toBe("węzeł 220/400 kV PSE do 12,5 km");
  });

  it("switches the node filter off for an empty or out-of-range value", () => {
    expect(DEFAULT_FILTERS.maxNodeKm).toBeNull();
    expect(parseNodeKm("12,5")).toBe(12.5);
    expect(parseNodeKm(" 15 ")).toBe(15);
    for (const bad of [null, "", "0", "-3", "201", "abc", "12,5,1"]) expect(parseNodeKm(bad)).toBeNull();
    expect(parseFilters(new URLSearchParams("wezel=abc")).maxNodeKm).toBeNull();
  });

  it("keeps the place filter in the URL, so a filtered list can be shared", () => {
    const filters = { ...DEFAULT_FILTERS, voivodeship: "14", powiat: "1421" };
    const params = toParams(filters);
    expect(params.toString()).toBe("woj=14&powiat=1421");
    expect(parseFilters(params)).toEqual(filters);
    expect(parseFilters(new URLSearchParams("woj=14"))).toEqual({ ...DEFAULT_FILTERS, voivodeship: "14" });
  });

  it("derives the voivodeship from a powiat and drops codes of the wrong shape", () => {
    expect(parseFilters(new URLSearchParams("powiat=1421")).voivodeship).toBe("14");
    expect(parseFilters(new URLSearchParams("powiat=14&woj=abc"))).toEqual(DEFAULT_FILTERS);
    expect(parseFilters(new URLSearchParams("woj=1421")).voivodeship).toBe("");
  });

  it("names the place in the card and the list as gmina, powiat, województwo", () => {
    const place = { gmina: "Brwinów", powiat: "powiat pruszkowski", voivodeship: "mazowieckie" };
    expect(placeLine(place)).toBe("gm. Brwinów, pow. pruszkowski");
    expect(placeLine(place, true)).toBe("gm. Brwinów, pow. pruszkowski, woj. mazowieckie");
    expect(placeLine({ gmina: null, powiat: "Warszawa", voivodeship: null })).toBe("pow. Warszawa");
    expect(placeLine({ gmina: null, powiat: null, voivodeship: null })).toBe("");
  });

  it("ignores values that are not offered in the UI", () => {
    const parsed = parseFilters(new URLSearchParams("sort=name&minMw=7&minHa=abc"));
    expect(parsed).toEqual(DEFAULT_FILTERS);
  });
});

describe("profile and verdict", () => {
  it("round-trips through the URL, with the promising sites as the clean default", () => {
    const filters = { ...DEFAULT_FILTERS, profile: "container" as const, group: "manual" as const };
    expect(toParams(filters).toString()).toBe("profile=container&ocena=manual");
    expect(parseFilters(toParams(filters))).toEqual(filters);
    expect(toParams({ ...filters, group: "promising" }).toString()).toBe("profile=container");
  });

  it("ignores unknown values, and the old switch that hid rejected sites", () => {
    expect(parseFilters(new URLSearchParams("profile=hyperscale&ocena=best&hideRed=1"))).toEqual(DEFAULT_FILTERS);
  });

  it("groups a site by the picked profile, or by the better data-centre verdict without one", () => {
    const site = { profile_categories: { built: "red", container: "yellow", pse100: "manual" } } as const;
    expect([siteGroup(site, ""), siteGroup(site, "built"), siteGroup(site, "container"), siteGroup(site, "pse100")]).toEqual(["promising", "red", "promising", "manual"]);
    // Two rejections are needed to reject; PSE 100+ does not speak for the others.
    expect(siteGroup({ profile_categories: { built: "red", container: "manual", pse100: "green" } }, "")).toBe("manual");
    expect(siteGroup({ profile_categories: { built: "red", container: "red" } }, "")).toBe("red");
    // Stored before profiles existed: nobody judged it.
    expect(siteGroup({ profile_categories: null }, "built")).toBe("manual");
  });
});

describe("focusFromParams", () => {
  it("reads a point from the link and ignores a missing or invalid one", () => {
    expect(focusFromParams(new URLSearchParams("lat=52.2&lon=20.8&zoom=9&site=s1"))).toEqual({ siteId: "s1", lat: 52.2, lon: 20.8, zoom: 9 });
    expect(focusFromParams(new URLSearchParams("lat=52.2&lon=20.8"))?.zoom).toBeUndefined();
    expect(focusFromParams(new URLSearchParams("lat=52.2"))).toBeNull();
    expect(focusFromParams(new URLSearchParams("lat=abc&lon=20.8"))).toBeNull();
    expect(focusFromParams(new URLSearchParams(""))).toBeNull();
  });
});
