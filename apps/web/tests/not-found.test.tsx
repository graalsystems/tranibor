// SPDX-License-Identifier: Apache-2.0
import { render, screen } from "@testing-library/react";
import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from "vitest";

import NotFound from "@/app/console-not-found";
import { loadCatalogue } from "@/lib/i18n";

vi.mock("@/components/docs-link", () => ({ LearnMore: () => null }));

/** An unknown address is answered in the person's language (it was Next's page, in English). */
beforeAll(async () => {
  await loadCatalogue("fr");
});
beforeEach(() => window.localStorage.clear());
afterEach(() => vi.restoreAllMocks());

describe("the page of an unknown address", () => {
  it.each([
    ["en-US", "Page not found", "Go to the home page"],
    ["fr-FR", "Page introuvable", "Aller à l'accueil"], // lang: fr-ok
  ])("says so in %s and leads home", (language, title, home) => {
    vi.spyOn(navigator, "language", "get").mockReturnValue(language);
    render(<NotFound />);
    expect(screen.getByRole("heading", { level: 1, name: title })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: home })).toHaveAttribute("href", "/");
  });
});
