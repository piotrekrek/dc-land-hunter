import { describe, expect, it } from "vitest";

import { DEFAULT_FILTERS, countActiveFilters, describeFilters, focusFromParams, isDefaultFilters, parseFilters, parseNodeKm, placeLine, toParams, uniqueBySiteId } from "./sites";

describe("countActiveFilters", () => {
  it("counts only the filters hidden in the panel, not sort or profile", () => {
    expect(countActiveFilters(DEFAULT_FILTERS)).toBe(0);
    expect(countActiveFilters({ ...DEFAULT_FILTERS, sort: "area", profile: "built", hideRed: true })).toBe(0);
    expect(countActiveFilters({ ...DEFAULT_FILTERS, minMw: 100, voivodeship: "14", powiat: "1421", maxNodeKm: 12.5, largeCampus: true })).toBe(5);
  });
});

describe("filter summary and reset", () => {
  it("says the defaults in one line", () => {
    expect(describeFilters(DEFAULT_FILTERS)).toBe("Filtry domyślne: od 60 MW");
    expect(isDefaultFilters(DEFAULT_FILTERS)).toBe(true);
  });

  it("counts sort as a change for the reset, but not for the filter line", () => {
    const sorted = { ...DEFAULT_FILTERS, sort: "area" as const };
    expect(describeFilters(sorted)).toBe("Filtry domyślne: od 60 MW");
    expect(isDefaultFilters(sorted)).toBe(false);
  });

  it("names a non-default minimum area, which an old link can still set", () => {
    expect(describeFilters({ ...DEFAULT_FILTERS, minMw: 100, minHa: 20 })).toBe("Filtry: od 100 MW, powierzchnia od 20 ha");
  });

  it("keeps a chosen area minimum in the line while the power filter is open", () => {
    expect(describeFilters({ ...DEFAULT_FILTERS, minMw: 0, minHa: 5, includeExcluded: true })).toBe(
      "Filtry: moc dowolna, powierzchnia od 5 ha, z wykluczonymi",
    );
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
    expect(describeFilters(filters)).toBe("Filtry: od 60 MW, węzeł 220/400 kV PSE do 12,5 km");
    expect(isDefaultFilters(filters)).toBe(false);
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

describe("profile filters", () => {
  it("round-trips a profile with hide-rejected through the URL", () => {
    const filters = { ...DEFAULT_FILTERS, profile: "container" as const, hideRed: true };
    expect(toParams(filters).toString()).toBe("profile=container&hideRed=1");
    expect(parseFilters(toParams(filters))).toEqual(filters);
  });

  it("ignores an unknown profile, and hide-rejected without one", () => {
    expect(parseFilters(new URLSearchParams("profile=hyperscale&hideRed=1"))).toEqual(DEFAULT_FILTERS);
    expect(toParams({ ...DEFAULT_FILTERS, hideRed: true }).toString()).toBe("");
  });

  it("names the profile in the filter line", () => {
    expect(describeFilters({ ...DEFAULT_FILTERS, profile: "built", hideRed: true })).toBe(
      "Filtry: od 60 MW, profil budowane, bez odrzuconych",
    );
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
