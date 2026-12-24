// SPDX-License-Identifier: Apache-2.0
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, type ReactNode } from "react";
import { hydrateRoot, type Root } from "react-dom/client";
import { renderToString } from "react-dom/server";
import { afterEach, describe, expect, it, vi } from "vitest";

import { OrgSettings } from "@/components/admin/org-settings";
import { Extrait } from "@/components/integrations/panel";

vi.mock("@/lib/session", () => ({ useSession: () => ({ org: "northwind", orgs: [], me: null }) }));

/**
 * What only the browser knows is drawn after hydration. Drawn during it, the server's HTML and the
 * first client render differ, and React discards the tree (error #418): seen on the integrations pages
 * (the copy button: the server has no clipboard) and on the organisation's settings (the currencies of
 * Node's ICU are not the browser's).
 */
let root: Root | undefined;

afterEach(() => {
  act(() => root?.unmount());
  root = undefined;
  document.body.replaceChildren();
  vi.restoreAllMocks();
});

/** The server's HTML, made with `server` in place, hydrated with `browser` in place: the errors React reports. */
async function hydrate(ui: ReactNode, server: () => void, browser: () => void) {
  const element = () => (
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { enabled: false } } })}>
      {ui}
    </QueryClientProvider>
  );
  server();
  const container = document.body.appendChild(document.createElement("div"));
  container.innerHTML = renderToString(element());
  browser();
  const errors: string[] = [];
  await act(async () => {
    root = hydrateRoot(container, element(), { onRecoverableError: (error) => errors.push(String(error)) });
  });
  return { container, errors };
}

const clipboard = (value: unknown) => () => void vi.spyOn(navigator, "clipboard", "get").mockReturnValue(value as Clipboard);

function copyButtons(container: HTMLElement): number {
  return [...container.querySelectorAll("button")].filter((button) => button.textContent === "Copy").length;
}

describe("hydration", () => {
  it("draws a snippet's copy button once hydrated, not on the server", async () => {
    Object.defineProperty(navigator, "clipboard", { configurable: true, get: () => undefined });
    const { container, errors } = await hydrate(<Extrait code="tranibor" />, clipboard(undefined), clipboard({}));
    expect(errors).toEqual([]);
    expect(copyButtons(container)).toBe(1);
  });

  it("lists the browser's currencies once hydrated, though the server knows others", async () => {
    const currencies = (codes: string[]) => () =>
      void vi.spyOn(Intl, "supportedValuesOf").mockReturnValue(codes);
    const { container, errors } = await hydrate(
      <OrgSettings org="northwind" canEdit={false} />,
      currencies(["CHF", "XCG"]),
      currencies(["CHF", "GBP"]),
    );
    expect(errors).toEqual([]);
    const listed = [...container.querySelectorAll("option")].map((option) => option.value);
    expect(listed).toEqual(expect.arrayContaining(["EUR", "USD", "CHF", "GBP"]));
    expect(listed).not.toContain("XCG");
  });
});
