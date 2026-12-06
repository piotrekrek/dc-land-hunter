import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { BackupGpz } from "./BackupGpz";

describe("BackupGpz", () => {
  it("renders nothing for a site stored before the fact existed", () => {
    const { container } = render(<BackupGpz features={{}} />);
    expect(container).toBeEmptyDOMElement();
  });

  it("shows the distance with source, date and confidence, as information only", () => {
    render(
      <BackupGpz
        features={{
          dist_second_gpz_km: { value: 12.34, source_id: "osm_power", as_of: "2026-12-01T00:00:00+00:00", confidence: "estimated" },
        }}
      />,
    );
    const section = screen.getByTestId("backup-gpz");
    expect(section).toHaveTextContent("Drugi najbliższy GPZ operatora");
    expect(section).toHaveTextContent("12,3 km");
    expect(section).toHaveTextContent("nie wpływa na wynik");
    expect(section).toHaveTextContent("osm_power, 01.12.2026 (szacunek)");
  });
});
