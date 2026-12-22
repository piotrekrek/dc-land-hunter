import { render, screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import type { ProfileVerdict } from "@/api/client";

import { ProfileCards } from "./ProfileCards";

const base: ProfileVerdict = { profile: "built", category: "green", score: 82, blockers: [], to_check: [], positives: [], red_flags: [] };

const profiles: Record<string, ProfileVerdict> = {
  built: {
    ...base,
    category: "red",
    score: 40,
    blockers: [{ key: "flood", text_pl: "strefa zalewowa 10% lub 1%: 62% terenu", source_id: "isok", as_of: "2026-10-01T00:00:00+00:00" }],
    to_check: [{ key: "road_access", text_pl: "Dostęp do drogi publicznej", blocking: false }],
  },
  container: {
    ...base,
    profile: "container",
    category: "manual",
    score: 60,
    to_check: [{ key: "zoning", text_pl: "Brak planu miejscowego w rejestrze", blocking: true }],
    positives: [{ key: "gpz110", text_pl: "GPZ 110 kV w odległości 0,8 km", source_id: null, as_of: null }],
  },
};

describe("ProfileCards", () => {
  it("renders nothing when the site has no profiles", () => {
    const { container } = render(<ProfileCards profiles={null} />);
    expect(container).toBeEmptyDOMElement();
  });

  it("leads each card with its deciding reason and a word, not only a colour", () => {
    render(<ProfileCards profiles={profiles} />);
    const built = screen.getByTestId("profile-built");
    expect(built).toHaveAttribute("data-category", "red");
    expect(within(built).getByText("Odpada")).toBeInTheDocument();
    expect(built).toHaveTextContent("strefa zalewowa 10% lub 1%: 62% terenu");
    const container = screen.getByTestId("profile-container");
    expect(within(container).getByText("Do weryfikacji")).toBeInTheDocument();
    expect(container).toHaveTextContent("Brak planu miejscowego w rejestrze");
  });

  it("explains in 'Dlaczego?' with source and date, and says what the result hangs on", () => {
    render(<ProfileCards profiles={profiles} />);
    const built = screen.getByTestId("profile-built");
    expect(built).toHaveTextContent("źródło: mapy zagrożenia powodziowego (ISOK), stan na 01.10.2026");
    expect(screen.getByTestId("profile-container")).toHaveTextContent("od tego zależy wynik");
  });

  it("gives the legal basis of an exclusion behind a tap, and none for a rule that is not a law", () => {
    const built: ProfileVerdict = {
      ...base,
      category: "red",
      blockers: [
        { key: "flood", text_pl: "strefa zalewowa 10% lub 1%: 62% terenu", source_id: "isok", as_of: null },
        { key: "area", text_pl: "za mała powierzchnia: 1,00 ha < 10,00 ha", source_id: null, as_of: null },
      ],
    };
    render(<ProfileCards profiles={{ ...profiles, built }} />);
    const card = screen.getByTestId("profile-built");
    const basis = within(card).getByTestId("legal-basis-flood");
    expect(within(basis).getByText("Podstawa prawna")).toBeInTheDocument();
    expect(basis).toHaveTextContent("art. 390 Prawa wodnego");
    expect(within(card).queryByTestId("legal-basis-area")).not.toBeInTheDocument();
  });

  it("leads with a red flag and lists it apart, so a penalised site never reads as clean", () => {
    const built: ProfileVerdict = {
      ...base,
      category: "yellow",
      red_flags: [{ key: "residential_within_m", text_pl: "zabudowa mieszkaniowa: tylko 6,0 ha terenu", source_id: null, as_of: null }],
      positives: [{ key: "gpz110", text_pl: "GPZ 110 kV w odległości 0,8 km", source_id: null, as_of: null }],
    };
    render(<ProfileCards profiles={{ ...profiles, built }} />);
    const card = screen.getByTestId("profile-built");
    expect(within(card).getByText("Warunkowo")).toBeInTheDocument();
    expect(card).toHaveTextContent("Czerwona flaga: zabudowa mieszkaniowa: tylko 6,0 ha terenu");
    expect(within(card).getByText("Czerwone flagi (decyzja zespołu)")).toBeInTheDocument();
  });

  it("warns that power figures are estimates", () => {
    render(<ProfileCards profiles={profiles} />);
    expect(screen.getByTestId("profiles")).toHaveTextContent("wiąże ekspertyza do warunków przyłączenia");
  });
});
