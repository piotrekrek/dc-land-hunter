import userEvent from "@testing-library/user-event";
import { render, screen } from "@testing-library/react";
import { expect, it } from "vitest";

import type { ResolveOut } from "@/api/client";

import { LayoutPanel } from "./LayoutPanel";

const ring = [[0,0],[300,0],[300,300],[0,300],[0,0]];
const layout: NonNullable<ResolveOut["layout"]> = {
  source_id: "uldk", as_of: "2026-12-29T08:30:00Z", confidence: "estimated",
  minimum_ha: 5, largest_ha: 9, width_m: 200, depth_m: 120,
  outlines: { A: [ring], B: [[[300,0],[400,0],[400,100],[300,100],[300,0]]] }, footprint: ring, losses: [
    {parcel_id: "A", remaining_ha: 4, effect: "below_minimum"},
    {parcel_id: "B", remaining_ha: 6, effect: "no_fit_found"},
  ],
};

it("separates losing the area from failing to find a layout", () => {
  render(<LayoutPanel layout={layout} />);
  expect(screen.getByText(/Poniżej progu/)).toHaveTextContent("A");
  expect(screen.getByText(/Areał wystarcza/)).toHaveTextContent("B");
  const paths = screen.getByRole("img").querySelectorAll("path");
  expect(paths[0]).toHaveAttribute("fill", "var(--bad)");
  expect(paths[1]).toHaveAttribute("fill", "var(--warn)");
  const legend = screen.getByRole("list", { name: "Legenda rysunku" });
  expect(legend).toHaveTextContent("mniej niż 5 ha");
  expect(legend).toHaveTextContent("powierzchnia wystarcza");
  expect(legend).toHaveTextContent("200 × 120 m");
  expect(legend).not.toHaveTextContent("Pozostałe");
});

it("only explains risks shown on the drawing", () => {
  render(<LayoutPanel layout={{ ...layout, losses: layout.losses.slice(1) }} />);
  const legend = screen.getByRole("list", { name: "Legenda rysunku" });
  expect(legend).not.toHaveTextContent("mniej niż");
  expect(legend).toHaveTextContent("powierzchnia wystarcza");
  expect(legend).toHaveTextContent("Pozostałe");
});

it("distinguishes missing geometry, a small site and an inconclusive search", () => {
  const view = render(<LayoutPanel layout={null} />);
  expect(screen.getByText(/Brak symulacji/)).toBeInTheDocument();
  view.rerender(<LayoutPanel layout={{ ...layout, footprint:null, largest_ha:4, losses:[] }} />);
  expect(screen.getByText(/Brakuje wymaganej powierzchni/)).toBeInTheDocument();
  view.rerender(<LayoutPanel layout={{ ...layout, footprint:null, losses:[] }} />);
  expect(screen.getByRole("list", { name: "Legenda rysunku" })).toHaveTextContent(/^Granice działek$/);
  expect(screen.getByText(/Inny układ/)).toBeInTheDocument();
});

it("shows a verified subset separately from parcel loss warnings", async () => {
  const purchase = { method: "exhaustive" as const, parcel_ids: ["A"], area_ha: 9, contiguous_ha: 9, omitted_ha: 1 };
  const set = { ...layout, purchase };
  const user = userEvent.setup();
  const view = render(<LayoutPanel layout={set} />);
  expect(screen.getByText(/Najmniej działek/)).toBeInTheDocument();
  await user.click(screen.getByRole("button", { name: /Pokaż wariant/ }));
  expect(screen.getByRole("img").querySelectorAll("[stroke-dasharray]")).toHaveLength(1);
  const legend = screen.getByRole("list", { name: "Legenda rysunku" });
  expect(legend).toHaveTextContent("Działki poza zakupem");
  expect(legend).not.toHaveTextContent("Bez tej działki");
  await user.click(screen.getByText(/Numery działek/));
  expect(screen.getByText("A", {selector: "li"})).toBeVisible();
  expect(screen.queryByText("B", {selector: "li"})).toBeNull();
  await user.click(screen.getByRole("button", { name: /Pokaż ryzyka/ }));
  expect(screen.getByRole("img").querySelector("[stroke-dasharray]")).toHaveAttribute("stroke-dasharray", "2 2");
  expect(legend).toHaveTextContent("Bez tej działki");
  expect(legend).not.toHaveTextContent("Działki poza zakupem");
  view.rerender(<LayoutPanel layout={{ ...set, purchase: { ...purchase, method: "greedy" } }} />);
  expect(screen.getByText(/Wariant przybliżony/)).toBeVisible();
  expect(screen.queryByText(/Najmniej działek/)).toBeNull();
});
