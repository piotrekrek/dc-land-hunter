import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

import { renderWithProviders } from "@/test/render";

import { FeedbackReview } from "./FeedbackReview";

afterEach(() => vi.restoreAllMocks());

const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });

const row = (over: Record<string, unknown> = {}) => ({
  id: 7,
  site_id: "s1",
  reason: "built_up",
  comment: "trzy hale",
  snapshot: { gmina: "Brwinów", powiat: "powiat pruszkowski" },
  status: "new",
  created_at: "2026-12-18T10:00:00+00:00",
  author_email: "ann@example.org",
  can_delete: false,
  ...over,
});

function serve(role: "admin" | "member", items = [row()]) {
  return vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
    const req = input instanceof Request ? input : new Request(input, init);
    const path = new URL(req.url).pathname;
    if (path === "/api/auth/me") return json({ email: "x@example.org", role, mcp_access: false });
    if (path === "/api/feedback" && req.method === "GET") return json({ items, total: items.length });
    if (path === "/api/feedback/7" && req.method === "PATCH") return json(row({ status: "confirmed" }));
    return json({}, 404);
  });
}

const urls = (spy: { mock: { calls: unknown[][] } }) =>
  spy.mock.calls.map((c) => c[0] as Request).map((r) => `${r.method} ${r.url.replace("http://localhost:3000", "")}`);

describe("FeedbackReview", () => {
  it("lists the reports with place, reason, text and author", async () => {
    serve("member");
    renderWithProviders(<FeedbackReview />);
    const tr = await screen.findByTestId("feedback-row");
    expect(tr).toHaveTextContent("18.12.2026");
    expect(within(tr).getByRole("link", { name: "Brwinów, powiat pruszkowski" })).toHaveAttribute("href", "/lokalizacje/s1");
    expect(tr).toHaveTextContent("Teren zabudowany");
    expect(tr).toHaveTextContent("trzy hale");
    expect(tr).toHaveTextContent("ann@example.org");
  });

  it("is read-only for a member", async () => {
    serve("member");
    renderWithProviders(<FeedbackReview />);
    const tr = await screen.findByTestId("feedback-row");
    expect(within(tr).queryByRole("combobox")).not.toBeInTheDocument();
    expect(tr).toHaveTextContent("Nowe");
  });

  it("lets an admin change the status", async () => {
    const fetchMock = serve("admin");
    renderWithProviders(<FeedbackReview />);
    await userEvent.selectOptions(await screen.findByLabelText("Status zgłoszenia 7"), "confirmed");
    await waitFor(() => expect(urls(fetchMock).some((u) => u.startsWith("PATCH") && u.endsWith("/api/feedback/7"))).toBe(true));
    const patch = fetchMock.mock.calls.map((c) => c[0] as Request).find((r) => r.method === "PATCH")!;
    expect(await patch.json()).toEqual({ status: "confirmed" });
  });

  it("filters by status and reason, and the CSV link follows the filters", async () => {
    const fetchMock = serve("member");
    renderWithProviders(<FeedbackReview />);
    await screen.findByTestId("feedback-row");
    expect(screen.getByRole("link", { name: /Eksportuj CSV/ })).toHaveAttribute("href", "/api/feedback.csv");
    await userEvent.selectOptions(screen.getByLabelText("Status"), "confirmed");
    await userEvent.selectOptions(screen.getByLabelText("Powód"), "grid");
    await waitFor(() => expect(urls(fetchMock).some((u) => u.includes("status=confirmed") && u.includes("reason=grid"))).toBe(true));
    expect(screen.getByRole("link", { name: /Eksportuj CSV/ })).toHaveAttribute("href", "/api/feedback.csv?status=confirmed&reason=grid");
  });

  it("says so when there are no reports", async () => {
    serve("member", []);
    renderWithProviders(<FeedbackReview />);
    expect(await screen.findByText("Brak zgłoszeń.")).toBeInTheDocument();
  });

  it("shows an error when the list cannot be read", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation(async () => json({}, 500));
    renderWithProviders(<FeedbackReview />);
    expect(await screen.findByText("Nie udało się wczytać zgłoszeń.")).toBeInTheDocument();
  });
});
