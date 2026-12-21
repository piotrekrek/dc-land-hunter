import { describe, expect, it } from "vitest";

import {
  formatCoordinates,
  linePopup,
  osmUrl,
  parcelCheckUrl,
  parseVoltages,
  placePopup,
  renderPopup,
  stationPopup,
} from "./popup";

const sp = (s: string) => s.replace(/\u00a0/g, " ");

describe("parseVoltages", () => {
  it("reads arrays, JSON strings, Postgres array text and single numbers", () => {
    expect(parseVoltages([110000, 15000])).toEqual([110000, 15000]);
    expect(parseVoltages("[110000,15000]")).toEqual([110000, 15000]);
    expect(parseVoltages("{400000,110000}")).toEqual([400000, 110000]);
    expect(parseVoltages(110000)).toEqual([110000]);
  });
  it("gives nothing for missing or unreadable values", () => {
    expect(parseVoltages(undefined)).toEqual([]);
    expect(parseVoltages(null)).toEqual([]);
    expect(parseVoltages("")).toEqual([]);
    expect(parseVoltages([0, "x"])).toEqual([]);
  });
});

describe("stationPopup", () => {
  const props = {
    osm_id: 123,
    name: "GPZ Konin Północ",
    operator: "Enea Operator",
    dso: "enea",
    cls: "GPZ_110_SN",
    confidence: "estimated",
    voltages: "[110000,15000]",
    foreign_operator: false,
  };

  it("describes a GPZ in Polish", () => {
    const m = stationPopup(props, 18.2, 52.2);
    expect(m.title).toBe("GPZ Konin Północ");
    const rows = Object.fromEntries(m.rows.map((r) => [r.label, sp(r.value)]));
    expect(rows["Rodzaj"]).toBe("GPZ 110 kV/SN");
    expect(rows["Napięcia"]).toBe("110 kV, 15 kV");
    expect(rows["Operator"]).toBe("Enea Operator");
    expect(rows["Wiarygodność"]).toBe("szacowane · źródło: OpenStreetMap");
    expect(rows["Położenie"]).toContain("nie pomiar geodezyjny");
    expect(m.coordinates).toBe("52,2; 18,2");
  });

  it("shows the wind and PV capacity and the owner's note of a PSE node, and nothing on a GPZ", () => {
    const node = { ...props, cls: "NODE_220_400", res_wind_mw: 120.4, res_solar_mw: 45, res_km: 30, station_note: "Modernizacja 2019" };
    const rows = Object.fromEntries(stationPopup(node, 18, 52).rows.map((r) => [r.label, sp(r.value)]));
    expect(rows["OZE w pobliżu"]).toBe("wiatr 120,4 MW, PV 45 MW w promieniu 30 km (OSM, szacunek)");
    expect(rows["Notatka"]).toBe("Modernizacja 2019");
    const plain = stationPopup({ ...node, res_wind_mw: null, station_note: null }, 18, 52).rows.map((r) => r.label);
    expect(plain).not.toContain("OZE w pobliżu");
    expect(plain).not.toContain("Notatka");
    expect(stationPopup({ ...node, cls: "GPZ_110_SN" }, 18, 52).rows.map((r) => r.label)).not.toContain("Notatka");
  });

  it("shows whose station it is and what decided it", () => {
    const rows = (p: Record<string, unknown>) =>
      Object.fromEntries(stationPopup({ ...props, ...p }, 15, 52).rows.map((r) => [r.label, r.value]));
    expect(rows({ station_class: "operator_gpz", class_source: "operator_list" })["Właściciel stacji"]).toBe(
      "stacja OSD/PSE · źródło: lista OSD",
    );
    expect(rows({ station_class: "generator", class_source: "name_pattern" })["Właściciel stacji"]).toBe(
      "stacja wytwórcy (farma, elektrownia) · źródło: wzorzec nazwy",
    );
    expect(rows({ station_class: "unknown", class_source: null })["Właściciel stacji"]).toBe("właściciel nieustalony");
    expect(rows({})["Właściciel stacji"]).toBeUndefined();
  });

  it("flags a non-utility owner as a possible brownfield", () => {
    const m = stationPopup({ ...props, operator: "KGHM", dso: null, foreign_operator: "true" }, 18, 52);
    expect(m.rows.find((r) => r.label === "Operator")?.value).toContain("obcy operator");
  });

  it("copes with a bare tile: no name, no operator, no voltages", () => {
    const m = stationPopup({ cls: "UNKNOWN_VOLTAGE", confidence: "missing" }, 18, 52);
    expect(m.title).toBe("Stacja bez nazwy");
    expect(m.rows.map((r) => r.label)).toEqual(["Rodzaj", "Wiarygodność", "Położenie"]);
    expect(m.links.map((l) => l.label)).toEqual(["Otwórz w Mapach Google", "Sprawdź działkę w tym miejscu"]); // no OSM link without an id
  });

  it("links to Google Maps and to the OSM node or way", () => {
    const node = stationPopup({ ...props, osm_id: 123 }, 18.5, 52.25);
    expect(node.links[0]?.href).toBe("https://www.google.com/maps?q=52.250000,18.500000");
    expect(node.links[1]?.href).toBe("https://www.openstreetmap.org/node/123");
    expect(osmUrl(1_000_000_000_042)).toBe("https://www.openstreetmap.org/way/42");
  });
});

describe("linePopup", () => {
  it("shows voltage and circuits", () => {
    const m = linePopup({ osm_id: 5, voltage: 400000, circuits: 2, confidence: "estimated" }, 17, 51);
    expect(sp(m.title)).toBe("Linia 400 kV");
    expect(m.rows.find((r) => r.label === "Obwody")?.value).toBe("2 tory");
  });
  it("shows name, ref, operator, circuits and cables from OSM, marked as an estimate", () => {
    const m = linePopup(
      {
        osm_id: 5,
        voltage: 110000,
        name: "Piaski - Żabno",
        ref: "110-123",
        operator: "Enea Operator",
        dso: "enea",
        circuits: 2,
        cables: 6,
        confidence: "estimated",
      },
      17,
      51,
    );
    expect(sp(m.title)).toBe("Linia 110 kV „Piaski - Żabno” (110-123)");
    expect(m.rows.find((r) => r.label === "Operator")?.value).toContain("Enea");
    expect(m.rows.find((r) => r.label === "Obwody")?.value).toBe("2 tory");
    expect(m.rows.find((r) => r.label === "Przewody")?.value).toBe("6");
    expect(m.rows.some((r) => /szacunek|szacowan/i.test(r.value))).toBe(true);
  });
  it("inflects the circuit count in Polish", () => {
    const label = (n: number) =>
      linePopup({ voltage: 110000, circuits: n }, 17, 51).rows.find((r) => r.label === "Obwody")?.value;
    expect([label(1), label(4), label(5), label(12), label(22)]).toEqual([
      "1 tor",
      "4 tory",
      "5 torów",
      "12 torów",
      "22 tory",
    ]);
  });
  it("copes with no voltage", () => {
    expect(linePopup({}, 17, 51).title).toBe("Linia WN");
  });
});

describe("renderPopup", () => {
  it("never interprets data as HTML", () => {
    const m = stationPopup(
      {
        name: '<img src=x onerror="alert(1)">',
        operator: "<b>x</b>",
        cls: "GPZ_110_SN",
      },
      18,
      52,
    );
    const el = renderPopup(m);
    expect(el.querySelector("img")).toBeNull();
    expect(el.querySelector("b")).toBeNull();
    expect(el.textContent).toContain('<img src=x onerror="alert(1)">');
  });
  it("opens links in a new tab without opener access", () => {
    const el = renderPopup(stationPopup({ osm_id: 1, cls: "GPZ_110_SN" }, 18, 52));
    for (const a of el.querySelectorAll<HTMLAnchorElement>("a:not([href^='/'])")) {
      expect(a.target).toBe("_blank");
      expect(a.rel).toContain("noopener");
    }
  });
  it("copies the coordinates", async () => {
    const writeText = (s: string) => {
      written.push(s);
      return Promise.resolve();
    };
    const written: string[] = [];
    Object.defineProperty(navigator, "clipboard", {
      value: { writeText },
      configurable: true,
    });
    const el = renderPopup(stationPopup({ cls: "GPZ_110_SN" }, 18.5, 52.25));
    el.querySelector("button")?.click();
    await Promise.resolve();
    expect(written).toEqual([formatCoordinates(18.5, 52.25)]);
  });
});

describe("parcel check link", () => {
  it("prefills the page with the point as 'lat lon'", () => {
    expect(parcelCheckUrl(18.2, 52.2)).toBe("/sprawdz-dzialke?q=52.20000%2018.20000");
  });

  it("is in every popup, opens in the same tab, and external links still open a new one", () => {
    for (const model of [stationPopup({ name: "GPZ" }, 18.2, 52.2), linePopup({ voltage: 110000 }, 18.2, 52.2), placePopup(18.2, 52.2)]) {
      const root = renderPopup(model);
      const check = root.querySelector<HTMLAnchorElement>("a[href^='/sprawdz-dzialke']");
      expect(check?.textContent).toBe("Sprawdź działkę w tym miejscu");
      expect(check?.target).toBe("");
      expect(root.querySelector<HTMLAnchorElement>("a[href^='https://www.google.com/maps']")?.target).toBe("_blank");
    }
  });

  it("names the place and shows the coordinates", () => {
    const m = placePopup(18.2, 52.2);
    expect(m.title).toBe("Wybrane miejsce");
    expect(m.coordinates).toBe(formatCoordinates(18.2, 52.2));
  });
});
