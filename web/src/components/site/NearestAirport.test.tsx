import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { NearestAirport } from "./NearestAirport";

const fact = (value: string | number) => ({ value, source_id: "airports", as_of: "2026-12-16T00:00:00+00:00", confidence: "estimated" as const });

describe("NearestAirport", () => {
  it("renders nothing for a site stored before the fact existed", () => {
    const { container } = render(<NearestAirport features={{}} />);
    expect(container).toBeEmptyDOMElement();
  });

  it("shows the airport and the straight-line distance, as information only", () => {
    render(<NearestAirport features={{ dist_airport_km: fact(24.2), airport_name: fact("Katowice (KTW)") }} />);
    const section = screen.getByTestId("nearest-airport");
    expect(section).toHaveTextContent("Lotnisko Katowice (KTW)");
    expect(section).toHaveTextContent("24 km");
    expect(section).toHaveTextContent("nie wpływa na wynik");
    expect(section).toHaveTextContent("airports, 16.12.2026 (szacunek)");
  });

  it("keeps one decimal under 10 km", () => {
    render(<NearestAirport features={{ dist_airport_km: fact(2.34), airport_name: fact("Łódź (LCJ)") }} />);
    expect(screen.getByTestId("nearest-airport")).toHaveTextContent("2,3 km");
  });
});
