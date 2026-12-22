import { describe, expect, it } from "vitest";

import { scalePosition, surroundings } from "./surroundings";

const fact = (value: number | string) => ({ value, source_id: "gdos", as_of: null, confidence: "verified" as const });

describe("scalePosition", () => {
  it("places 100 m at the start and 100 km at the end, and keeps the rest on the scale", () => {
    expect([0, 0.1, 1, 10, 100, 400].map((km) => Math.round(scalePosition(km)))).toEqual([0, 0, 33, 67, 100, 100]);
  });
});

describe("surroundings", () => {
  it("leaves out what the site was stored without", () => {
    expect(surroundings({ features: {}, nearby_grid: {} })).toEqual([]);
  });

  it("reads metres as kilometres and sorts the grid by distance", () => {
    const [grid, access] = surroundings({
      features: { dist_line110_km: fact(3), dist_public_road_m: fact(227) },
      nearby_grid: { operator_gpz_km: 8.1, customer_station_km: 1 },
    });
    expect(grid!.places.map((p) => p.label)).toEqual(["Stacja zakładowa 110 kV", "Linia 110 kV", "GPZ operatora"]);
    expect(access!.places).toEqual([{ label: "Droga publiczna", km: 0.227, kind: "access" }]);
  });

  it("says when the site lies in a protected area, and when the nearest one is unknown", () => {
    const [nature] = surroundings({ features: { dist_natura2000_km: fact(0), dist_nature_reserve_km: fact(4) }, nearby_grid: {} });
    expect(nature!.places[0]).toMatchObject({ label: "Natura 2000", km: 0, note: "teren w obszarze" });
    expect(nature!.places[2]).toMatchObject({ label: "Park narodowy", km: null });
  });
});
