import { screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { OpsJobs } from "@/api/client";
import { AppShell } from "@/components/layout/AppShell";
import { mockFetch, renderWithProviders } from "@/test/render";

import { JobsPage } from "./JobsPage";

const ops: OpsJobs = {
  counts: { pending: 1, running: 0, done: 5, failed: 2 },
  failing_powiats: [
    { teryt: "0202", name: "powiat dzierżoniowski", failed_at: "2026-10-20T23:01:00Z", error: "IntegrityError: duplicate key" },
  ],
  attention: 3,
  recent: [
    {
      id: 61,
      kind: "search",
      status: "failed",
      skipped: false,
      outcome: "failed",
      reason_code: "database_error",
      stopped_before: null,
      powiat: "0202",
      powiat_name: "powiat dzierżoniowski",
      requested_by: "planner",
      created_at: "2026-10-20T23:00:03Z",
      finished_at: "2026-10-20T23:01:00Z",
      error: "IntegrityError: duplicate key",
    },
    {
      id: 60,
      kind: "discover",
      status: "done",
      skipped: false,
      outcome: "completed",
      reason_code: null,
      stopped_before: null,
      powiat: null,
      powiat_name: null,
      requested_by: "ala@example.org",
      created_at: "2026-10-20T20:00:00Z",
      finished_at: "2026-10-20T20:01:00Z",
      error: null,
    },
    {
      id: 59,
      kind: "search",
      status: "done",
      skipped: true,
      outcome: "skipped",
      reason_code: "window_closed",
      stopped_before: "score",
      powiat: "0201",
      powiat_name: "powiat bolesławiecki",
      requested_by: "planner",
      created_at: "2026-10-20T01:00:00Z",
      finished_at: "2026-10-20T06:16:00Z",
      error: null,
    },
  ],
};

const admin = { email: "ala@example.org", role: "admin" };
const member = { email: "ala@example.org", role: "member" };

afterEach(() => {
  vi.restoreAllMocks();
});

/** A fake API that keeps the account's `seen_at` the way the server does: shared by every "device" (render). */
function accountServer(payload: () => OpsJobs) {
  const state = { seenAt: null as string | null, posts: [] as unknown[] };
  const spy = vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
    const request = input instanceof Request ? input : new Request(new URL(String(input), "http://localhost"), init);
    const path = new URL(request.url).pathname;
    const json = (body: unknown) =>
      new Response(JSON.stringify(body), { status: 200, headers: { "Content-Type": "application/json" } });
    if (path === "/api/auth/me") return json(admin);
    if (path === "/api/ops/jobs/seen" && request.method === "POST") {
      const body = (await request.json()) as { up_to: string };
      state.posts.push(body);
      if (!state.seenAt || Date.parse(body.up_to) > Date.parse(state.seenAt)) state.seenAt = body.up_to;
      return json({ seen_at: state.seenAt });
    }
    if (path === "/api/ops/jobs") return json({ ...payload(), seen_at: state.seenAt });
    return new Response("not found", { status: 404 });
  });
  return { state, spy };
}

describe("JobsPage", () => {
  it("says what a finished job really did: skipped, or only part of the work, and why", async () => {
    const partial = { ...ops.recent[1]!, id: 62, kind: "deepen", outcome: "partial" as const, reason_code: "window_closed" };
    mockFetch({ "/api/ops/jobs": { ...ops, recent: [partial, ops.recent[2]!, ops.recent[1]!] }, "/api/auth/me": admin });
    renderWithProviders(<JobsPage />);
    const rows = await screen.findAllByTestId("job-row");
    expect(within(rows[0]!).getByText("Częściowo")).toBeInTheDocument();
    expect(within(rows[0]!).getByText("Skończyło się okno nocne.")).toBeInTheDocument();
    expect(within(rows[1]!).getByText("Pominięte")).toBeInTheDocument();
    expect(within(rows[2]!).getByText("Zakończone")).toBeInTheDocument();
  });

  it("shows the failing powiat, the counts and the recent jobs in Polish", async () => {
    mockFetch({ "/api/ops/jobs": ops, "/api/auth/me": admin });
    renderWithProviders(<JobsPage />);
    const failing = await screen.findByTestId("failing-powiat");
    expect(within(failing).getByText(/powiat dzierżoniowski/)).toBeInTheDocument();
    expect(within(failing).getByText("IntegrityError: duplicate key")).toBeInTheDocument();
    expect(within(failing).getByText(/Błąd w programie/)).toBeInTheDocument();
    expect(within(failing).getByText("Szczegóły")).toBeInTheDocument();
    const rows = screen.getAllByTestId("job-row");
    expect(rows).toHaveLength(3);
    expect(within(rows[0]!).getByText("Błąd")).toBeInTheDocument();
    expect(within(rows[0]!).getByText("Wyszukiwanie")).toBeInTheDocument();
    expect(within(rows[1]!).getByText("Zakończone")).toBeInTheDocument();
    // taken after the night window: it did nothing, so it must not look like a finished search
    expect(within(rows[2]!).getByText("Pominięte")).toBeInTheDocument();
    expect(within(rows[2]!).queryByText("Zakończone")).not.toBeInTheDocument();
    expect(within(screen.getByRole("group", { name: "Podsumowanie zadań" })).getByText("2")).toBeInTheDocument();
  });

  it("says so when every powiat's latest search succeeded", async () => {
    mockFetch({ "/api/ops/jobs": { ...ops, failing_powiats: [], attention: 0 }, "/api/auth/me": admin });
    renderWithProviders(<JobsPage />);
    expect(await screen.findByText(/zakończyło się sukcesem/)).toBeInTheDocument();
    expect(screen.queryByTestId("failing-powiat")).not.toBeInTheDocument();
  });

  it("refuses a member without asking the API for job data", async () => {
    const fetchMock = mockFetch({ "/api/ops/jobs": ops, "/api/auth/me": member });
    renderWithProviders(<JobsPage />);
    expect(await screen.findByText("Brak uprawnień")).toBeInTheDocument();
    const paths = fetchMock.mock.calls.map(([input]) => new URL(String(input instanceof Request ? input.url : input), "http://localhost").pathname);
    expect(paths).not.toContain("/api/ops/jobs");
  });
});

describe("navigation alert", () => {
  it("shows the attention count to an admin", async () => {
    mockFetch({ "/api/ops/jobs": ops, "/api/auth/me": admin });
    renderWithProviders(<AppShell />);
    expect((await screen.findAllByTestId("jobs-attention"))[0]).toHaveTextContent("3");
    const link = within(screen.getByRole("navigation", { name: "Skróty" })).getByRole("link", { name: "Zadania: 3 do sprawdzenia" });
    expect(link).toHaveAttribute("href", "/zadania");
    expect(link).toHaveTextContent("3");
  });

  it("hides the entry and the badge from a member", async () => {
    mockFetch({ "/api/ops/jobs": ops, "/api/auth/me": member });
    renderWithProviders(<AppShell />);
    await screen.findByText("Mapa i lista");
    expect(screen.queryByRole("link", { name: /Zadania/ })).not.toBeInTheDocument();
    expect(screen.queryByTestId("jobs-attention")).not.toBeInTheDocument();
  });
});

describe("navigation alert as a notification counter", () => {
  it("clears after the Zadania page was opened and returns for a newer failure", async () => {
    let current: OpsJobs = ops;
    const { state } = accountServer(() => current);
    const first = renderWithProviders(
      <>
        <AppShell />
        <JobsPage />
      </>,
    );
    await screen.findByTestId("failing-powiat");
    await waitFor(() => expect(screen.queryByTestId("jobs-attention")).not.toBeInTheDocument());
    // the newest failure the page showed is reported, not the client's clock
    expect(state.posts).toEqual([{ up_to: "2026-10-20T23:01:00.000Z" }]);
    first.unmount();

    // same failures after a reload: still seen
    const second = renderWithProviders(<AppShell />);
    await screen.findByText("Mapa i lista");
    await screen.findByRole("link", { name: "Zadania" });
    expect(screen.queryByTestId("jobs-attention")).not.toBeInTheDocument();
    second.unmount();

    // a failure after the visit brings the badge back
    current = {
      ...ops,
      attention: 4,
      failing_powiats: [
        ...ops.failing_powiats,
        { teryt: "0203", name: "powiat X", failed_at: "2026-10-21T23:01:00Z", error: "boom" },
      ],
    };
    renderWithProviders(<AppShell />);
    expect((await screen.findAllByTestId("jobs-attention"))[0]).toHaveTextContent("4");
  });

  it("clears on another device of the same account (fresh query cache, nothing in localStorage)", async () => {
    accountServer(() => ops);
    const phone = renderWithProviders(<AppShell />);
    expect((await screen.findAllByTestId("jobs-attention"))[0]).toHaveTextContent("3");
    phone.unmount();

    const laptop = renderWithProviders(<JobsPage />);
    await screen.findByTestId("failing-powiat");
    await waitFor(() => expect(localStorage.length).toBe(0));
    laptop.unmount();

    renderWithProviders(<AppShell />); // the phone again, new cache: the server remembers
    await screen.findByRole("link", { name: "Zadania" });
    expect(screen.queryByTestId("jobs-attention")).not.toBeInTheDocument();
  });

  it("keeps the badge for a failure without a timestamp", async () => {
    const undated: OpsJobs = {
      ...ops,
      failing_powiats: [{ teryt: "0202", name: "powiat X", failed_at: null, error: "boom" }],
      recent: [],
      seen_at: "2030-01-01T00:00:00Z",
    };
    accountServer(() => undated);
    renderWithProviders(<AppShell />);
    expect((await screen.findAllByTestId("jobs-attention"))[0]).toHaveTextContent("3");
  });
});
