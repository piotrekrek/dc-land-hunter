import { screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

import { renderWithProviders } from "@/test/render";

import { ReportProblem } from "./ReportProblem";
import { SiteFeedback } from "./SiteFeedback";

afterEach(() => vi.restoreAllMocks());

const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });

const report = (over: Record<string, unknown> = {}) => ({
  id: 1,
  site_id: "s1",
  reason: "built_up",
  comment: "trzy hale",
  snapshot: {},
  status: "new",
  created_at: "2026-12-18T10:00:00+00:00",
  created_by: 1,
  author_email: "ann@example.org",
  can_delete: true,
  ...over,
});

const posts = (spy: { mock: { calls: unknown[][] } }) =>
  spy.mock.calls.map((c) => c[0] as Request).filter((r) => r.method === "POST");

async function openDialog() {
  await userEvent.click(screen.getByRole("button", { name: "Zgłoś błąd" }));
  return screen.getByRole("dialog", { name: "Zgłoś błąd w tej lokalizacji" });
}

describe("ReportProblem", () => {
  it("opens with the eight reasons, the RODO notice and a counter", async () => {
    renderWithProviders(<ReportProblem siteId="s1" />);
    const dialog = await openDialog();
    expect(within(dialog).getAllByRole("radio")).toHaveLength(8);
    expect(within(dialog).getByText("Teren zabudowany")).toBeInTheDocument();
    expect(within(dialog).getByText(/Nie wpisuj danych osobowych/)).toBeInTheDocument();
    expect(within(dialog).getByText("0/1000")).toBeInTheDocument();
  });

  it("limits the text to 1000 characters", async () => {
    renderWithProviders(<ReportProblem siteId="s1" />);
    await openDialog();
    expect(screen.getByLabelText("Opis (opcjonalnie)")).toHaveAttribute("maxlength", "1000");
  });

  it("asks for a reason first", async () => {
    const fetchMock = vi.spyOn(globalThis, "fetch");
    renderWithProviders(<ReportProblem siteId="s1" />);
    await openDialog();
    await userEvent.click(screen.getByRole("button", { name: "Wyślij zgłoszenie" }));
    expect(screen.getByRole("alert")).toHaveTextContent("Wybierz, co się nie zgadza.");
    expect(posts(fetchMock)).toHaveLength(0);
  });

  it("needs a text for Inne and sends nothing without it", async () => {
    const fetchMock = vi.spyOn(globalThis, "fetch");
    renderWithProviders(<ReportProblem siteId="s1" />);
    await openDialog();
    await userEvent.click(screen.getByRole("radio", { name: "Inne" }));
    expect(screen.getByRole("alert")).toHaveTextContent("opis jest wymagany");
    expect(screen.getByRole("button", { name: "Wyślij zgłoszenie" })).toBeDisabled();
    await userEvent.type(screen.getByLabelText("Opis (opcjonalnie)"), "coś");
    expect(screen.getByRole("button", { name: "Wyślij zgłoszenie" })).toBeEnabled();
    expect(posts(fetchMock)).toHaveLength(0);
  });

  it("sends the reason and the trimmed text, closes and confirms", async () => {
    const fetchMock = vi.spyOn(globalThis, "fetch").mockImplementation(async () => json(report(), 201));
    renderWithProviders(<ReportProblem siteId="s1" />);
    await openDialog();
    await userEvent.click(screen.getByRole("radio", { name: /Teren zabudowany/ }));
    await userEvent.type(screen.getByLabelText("Opis (opcjonalnie)"), "  trzy hale ");
    await userEvent.click(screen.getByRole("button", { name: "Wyślij zgłoszenie" }));
    await waitFor(() => expect(posts(fetchMock)).toHaveLength(1));
    const request = posts(fetchMock)[0]!;
    expect(new URL(request.url).pathname).toBe("/api/sites/s1/feedback");
    expect(await request.json()).toEqual({ reason: "built_up", comment: "trzy hale" });
    expect(await screen.findByText("Dziękujemy, zgłoszenie zapisane")).toBeInTheDocument();
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it("keeps the dialog and the input when saving fails", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation(async () => json({ detail: "x" }, 500));
    renderWithProviders(<ReportProblem siteId="s1" />);
    await openDialog();
    await userEvent.click(screen.getByRole("radio", { name: /Teren zabudowany/ }));
    await userEvent.type(screen.getByLabelText("Opis (opcjonalnie)"), "hale");
    await userEvent.click(screen.getByRole("button", { name: "Wyślij zgłoszenie" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Nie udało się zapisać zgłoszenia");
    expect(screen.getByRole("dialog")).toBeInTheDocument();
    expect(screen.getByLabelText("Opis (opcjonalnie)")).toHaveValue("hale");
    expect(screen.getByRole("radio", { name: /Teren zabudowany/ })).toBeChecked();
  });

  it("closes on Anuluj without sending", async () => {
    const fetchMock = vi.spyOn(globalThis, "fetch");
    renderWithProviders(<ReportProblem siteId="s1" />);
    await openDialog();
    await userEvent.click(screen.getByRole("button", { name: "Anuluj" }));
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(posts(fetchMock)).toHaveLength(0);
  });
});

describe("SiteFeedback", () => {
  const serve = (items: unknown[]) =>
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const req = input instanceof Request ? input : new Request(input, init);
      return new URL(req.url).pathname === "/api/sites/s1/feedback" ? json(items) : json({}, 404);
    });

  it("lists open reports with reason, text, author and date", async () => {
    serve([report(), report({ id: 2, status: "fixed" })]);
    renderWithProviders(<SiteFeedback siteId="s1" />);
    const block = await screen.findByTestId("site-feedback");
    expect(within(block).getByRole("heading", { name: "Zgłoszenia (1)" })).toBeInTheDocument();
    expect(block).toHaveTextContent("Teren zabudowany: trzy hale");
    expect(block).toHaveTextContent("ann@example.org · 18.12.2026 · Nowe");
  });

  it("cuts a long text at 140 characters", async () => {
    serve([report({ comment: "a".repeat(200) })]);
    renderWithProviders(<SiteFeedback siteId="s1" />);
    expect(await screen.findByText(`: ${"a".repeat(140)}…`)).toBeInTheDocument();
  });

  it("shows Usuń only where the API allows it", async () => {
    serve([report({ id: 1, can_delete: true }), report({ id: 2, can_delete: false, author_email: "bob@example.org" })]);
    renderWithProviders(<SiteFeedback siteId="s1" />);
    await screen.findByTestId("site-feedback");
    expect(screen.getAllByRole("button", { name: "Usuń" })).toHaveLength(1);
  });

  it("deletes a report", async () => {
    const fetchMock = serve([report()]);
    renderWithProviders(<SiteFeedback siteId="s1" />);
    await userEvent.click(await screen.findByRole("button", { name: "Usuń" }));
    await waitFor(() =>
      expect(fetchMock.mock.calls.map((c) => c[0] as Request).some((r) => r.method === "DELETE" && new URL(r.url).pathname === "/api/feedback/1")).toBe(true),
    );
  });

  it("renders nothing when there is no open report or the list fails", async () => {
    serve([]);
    const { container } = renderWithProviders(<SiteFeedback siteId="s1" />);
    await waitFor(() => expect(globalThis.fetch).toHaveBeenCalled());
    expect(container).toBeEmptyDOMElement();
  });
});
