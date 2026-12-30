import userEvent from "@testing-library/user-event";
import { render, screen } from "@testing-library/react";
import { expect, it } from "vitest";

import type { ResolveOut } from "@/api/client";

import { LayoutPanel } from "./LayoutPanel";

const ring = [[0,0],[300,0],[300,300],[0,300],[0,0]];
const layout: NonNullable<ResolveOut["layout"]> = {
  source_id: "uldk", as_of: "2026-12-29T08:30:00Z", confidence: "estimated",
  minimum_ha: 5, largest_ha: 9, width_m: 200, depth_m: 120,
  outlines: { A: [ring] }, footprint: ring, losses: [
    {parcel_id: "A", remaining_ha: 4, effect: "below_minimum"},
    {parcel_id: "B", remaining_ha: 6, effect: "no_fit_found"},
  ],
};

it("separates losing the area from failing to find a layout", () => {
  render(<LayoutPanel layout={layout} />);
  expect(screen.getByText(/Poniżej progu/)).toHaveTextContent("A");
  expect(screen.getByText(/Areał wystarcza/)).toHaveTextContent("B");
  expect(screen.getByRole("img").querySelectorAll("path")).toHaveLength(2);
});

it("distinguishes missing geometry, a small site and an inconclusive search", () => {
  const view = render(<LayoutPanel layout={null} />);
  expect(screen.getByText(/Brak symulacji/)).toBeInTheDocument();
  view.rerender(<LayoutPanel layout={{ ...layout, footprint:null, largest_ha:4, losses:[] }} />);
  expect(screen.getByText(/Brakuje wymaganej powierzchni/)).toBeInTheDocument();
  view.rerender(<LayoutPanel layout={{ ...layout, footprint:null, losses:[] }} />);
  expect(screen.getByText(/Inny układ/)).toBeInTheDocument();
});

it("shows a verified subset separately from parcel loss warnings", async () => {
  const purchase = { method: "exhaustive" as const, parcel_ids: ["A"], area_ha: 9, contiguous_ha: 9, omitted_ha: 1 };
  const set = { ...layout, losses: [], outlines: { A: [ring], B: [[[300,0],[400,0],[400,100],[300,100],[300,0]]] }, purchase };
  const user = userEvent.setup();
  const view = render(<LayoutPanel layout={set} />);
  expect(screen.getByText(/Najmniej działek/)).toBeInTheDocument();
  await user.click(screen.getByRole("button", { name: /Pokaż wariant/ }));
  expect(screen.getByRole("img").querySelectorAll("[stroke-dasharray]")).toHaveLength(1);
  await user.click(screen.getByText(/Numery działek/));
  expect(screen.getByText("A", {selector: "li"})).toBeVisible();
  expect(screen.queryByText("B", {selector: "li"})).toBeNull();
  await user.click(screen.getByRole("button", { name: /Pokaż ryzyka/ }));
  expect(screen.getByRole("img").querySelectorAll("[stroke-dasharray]")).toHaveLength(0);
  view.rerender(<LayoutPanel layout={{ ...set, purchase: { ...purchase, method: "greedy" } }} />);
  expect(screen.getByText(/Wariant przybliżony/)).toBeVisible();
  expect(screen.queryByText(/Najmniej działek/)).toBeNull();
});
