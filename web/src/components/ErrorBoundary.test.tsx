import { render, screen } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { ErrorBoundary } from "./ErrorBoundary";

function Boom(): never {
  throw new Error("render failed");
}

describe("ErrorBoundary", () => {
  beforeEach(() => {
    // React and the boundary log the caught error; keep the test output clean.
    vi.spyOn(console, "error").mockImplementation(() => {});
  });
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("shows a Polish message instead of a blank page when a screen throws", () => {
    render(
      <ErrorBoundary resetKey="/lokalizacje/site-a">
        <Boom />
      </ErrorBoundary>,
    );
    expect(screen.getByText("Coś poszło nie tak przy wyświetlaniu tej strony")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Odśwież stronę" })).toBeInTheDocument();
  });

  it("clears the error when the user goes to another screen", () => {
    const { rerender } = render(
      <ErrorBoundary resetKey="/a">
        <Boom />
      </ErrorBoundary>,
    );
    rerender(
      <ErrorBoundary resetKey="/a">
        <p>ekran</p>
      </ErrorBoundary>,
    );
    expect(screen.queryByText("ekran")).not.toBeInTheDocument();
    rerender(
      <ErrorBoundary resetKey="/b">
        <p>ekran</p>
      </ErrorBoundary>,
    );
    expect(screen.getByText("ekran")).toBeInTheDocument();
  });
});
