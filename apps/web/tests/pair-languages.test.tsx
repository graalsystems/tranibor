// SPDX-License-Identifier: Apache-2.0
import { render, screen } from "@testing-library/react";
import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from "vitest";

import PairPage from "@/app/pair/page";
import { api, ApiError } from "@/lib/api";
import { LOCALE_KEY, loadCatalogue } from "@/lib/i18n";

vi.mock("@/lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/api")>();
  return { ...real, api: { ...real.api, exchangeDevicePairing: vi.fn() } };
});

/**
 * `/pair` speaks the person's language, chosen as on every signed-out page: the stored choice, else the
 * browser's (a phone that scans a code has made no choice).
 */
beforeAll(async () => {
  await loadCatalogue("fr");
});
beforeEach(() => {
  window.localStorage.clear();
  vi.mocked(api.exchangeDevicePairing).mockReset();
  window.history.replaceState(null, "", "/pair#no");
});
afterEach(() => vi.restoreAllMocks());

const browserIn = (language: string) => void vi.spyOn(navigator, "language", "get").mockReturnValue(language);

describe("the pairing page", () => {
  it("is in English for an English browser", async () => {
    browserIn("en-GB");
    render(<PairPage />);
    expect(screen.getByRole("heading", { level: 1, name: "Pairing this phone" })).toBeInTheDocument();
    expect(await screen.findByText(/needs the link/)).toBeInTheDocument();
  });

  it("is in French for a French browser with nothing stored", async () => {
    browserIn("fr-FR");
    render(<PairPage />);
    expect(screen.getByRole("heading", { level: 1, name: "Appairage de ce téléphone" })).toBeInTheDocument(); // lang: fr-ok
    expect(await screen.findByText(/a besoin du lien/)).toBeInTheDocument(); // lang: fr-ok
    expect(screen.queryByText(/pairing code/i)).not.toBeInTheDocument();
  });

  it("says a used code is one in French too", async () => {
    window.localStorage.setItem(LOCALE_KEY, "fr");
    window.history.replaceState(null, "", "/pair#aaaaaaaaaaaaaaaaaaaaaaaa");
    vi.mocked(api.exchangeDevicePairing).mockRejectedValue(new ApiError(401, { title: "Not authenticated" }));
    render(<PairPage />);
    expect(await screen.findByText(/a expiré ou a déjà servi/)).toBeInTheDocument(); // lang: fr-ok
  });
});
