import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { RailDistance } from "./RailDistance";

describe("RailDistance", () => {
  it("renders nothing for a site stored before the fact existed", () => {
    const { container } = render(<RailDistance features={{}} />);
    expect(container).toBeEmptyDOMElement();
  });

  it("shows the distance in Polish with source, date and confidence, as information only", () => {
    render(
      <RailDistance
        features={{
          dist_rail_km: { value: 2.345, source_id: "osm_power", as_of: "2026-12-01T00:00:00+00:00", confidence: "estimated" },
        }}
      />,
    );
    const section = screen.getByTestId("rail-distance");
    expect(section).toHaveTextContent("Linia kolejowa");
    expect(section).toHaveTextContent("2,3 km");
    expect(section).toHaveTextContent("nie wpływa na wynik");
    expect(section).toHaveTextContent("osm_power, 01.12.2026 (szacunek)");
  });

  it("shows 0 km when a line crosses the site", () => {
    render(<RailDistance features={{ dist_rail_km: { value: 0, source_id: "osm_power", as_of: null, confidence: "estimated" } }} />);
    expect(screen.getByTestId("rail-distance")).toHaveTextContent("0 km");
  });
});
