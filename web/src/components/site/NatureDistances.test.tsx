import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { NatureDistances } from "./NatureDistances";

const fact = (value: number) => ({
  value,
  source_id: "gdos",
  as_of: "2026-10-14T00:00:00+00:00",
  confidence: "verified" as const,
});

describe("NatureDistances", () => {
  it("renders nothing for a site stored before the facts existed", () => {
    const { container } = render(<NatureDistances features={{}} />);
    expect(container).toBeEmptyDOMElement();
  });

  it("shows each distance, 0 inside an area, and a missing one as brak danych", () => {
    render(
      <NatureDistances
        features={{
          dist_natura2000_km: fact(0),
          dist_nature_reserve_km: fact(3.46),
          dist_landscape_park_km: fact(12),
        }}
      />,
    );
    const section = screen.getByTestId("nature-distances");
    expect(section).toHaveTextContent("Natura 20000 km (teren w obszarze)");
    expect(section).toHaveTextContent("Rezerwat przyrody3,5 km");
    expect(section).toHaveTextContent("Park narodowybrak danych");
    expect(section).toHaveTextContent("Park krajobrazowy (bez otuliny)12 km");
    expect(section).toHaveTextContent("nie wpływa na wynik");
    expect(section).toHaveTextContent("gdos, 14.10.2026 (zweryfikowane)");
  });
});
