import { fireEvent, render, screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { formatPln } from "@/lib/format";
import { amount, estimate, fields, keys, type Draft } from "@/lib/preparation";

import { PreparationCosts } from "./PreparationCosts";

const site = { area_ha: 5, project_mw: 60, it_mw: 48 };
const base: Draft = { station: "0", road: "0", fibre: "0", works: "0", other: "0" };

describe("preparation scenarios", () => {
  it("reverses the cheaper site for the cable and distinguishes grid power from IT", () => {
    const a = { ...base, land: "100", line: "3", cable: "3" };
    const b = { ...base, land: "200", line: "2", cable: "2" };
    expect(estimate(site, a, "line").total).toBe(17_000_000);
    expect(estimate(site, b, "line").total).toBe(18_000_000);
    expect(estimate(site, a, "cable").total).toBe(25_100_000);
    expect(estimate(site, b, "cable")).toMatchObject({ total: 23_400_000, perGrid: 390_000, perIT: 487_500 });
  });

  it("accounts for every cost once, even when the other route is unknown", () => {
    const d = { land: "1,5", station: "1", road: "2", fibre: "4", works: "8", other: "16", line: "0.5" };
    expect(estimate(site, d, "line").total).toBe(2_075_031);
    expect(estimate(site, d, "cable")).toMatchObject({ total: 75_031, missing: [fields.cable], perGrid: null, perIT: null });
    expect(estimate({ ...site, project_mw: 0, it_mw: 0 }, d, "line")).toMatchObject({ perGrid: null, perIT: null });
    expect(estimate({ ...site, area_ha: 0 }, d, "line").missing).toContain(fields.land);
    expect(estimate(site, {}, "line").total).toBeNull();
    expect(estimate(site, { ...d, land: "9000000000000" }, "line").overflow).toBe(true);
  });

  it("parses Polish amounts, rejecting invalid or ambiguous text", () => {
    expect(amount("1 000 000,45")).toBe(1_000_000.45);
    expect(amount("0")).toBe(0);
    for (const raw of ["", " ", "-4", "1e10", "0x1", "1,2.3", "100 00", "Infinity"]) expect(amount(raw)).toBeNull();
  });

  it("never shows a unit price for a partial variant and clears all assumptions", () => {
    render(<PreparationCosts site={site} />);
    const line = within(screen.getByTestId("preparation-line"));
    const cable = within(screen.getByTestId("preparation-cable"));
    for (const key of keys.filter((k) => k !== "cable")) {
      fireEvent.change(screen.getByLabelText(fields[key]), { target: { value: key === "land" ? "120" : "0" } });
    }
    expect(line.getByText(formatPln(100_000), { normalizer: (s) => s })).toBeVisible();
    expect(cable.getByText("Suma częściowa")).toBeVisible();
    expect(cable.queryByText("Za MW IT")).not.toBeInTheDocument();
    fireEvent.change(screen.getByLabelText(fields.fibre), { target: { value: "-2" } });
    expect(screen.getByText(/Wpisz poprawną/)).toBeVisible();
    expect(line.queryByText("Za MW poboru")).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Wyczyść założenia" }));
    expect(line.getByText("Brak kwot")).toBeVisible();
  });
});
