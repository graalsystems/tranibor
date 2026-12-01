// SPDX-License-Identifier: Apache-2.0
import { QueryClient, QueryClientProvider, useQuery } from "@tanstack/react-query";
import { act, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

vi.mock("next/navigation", () => ({ usePathname: () => "/p/sourcing/board" }));

/**
 * A page's first queries addressed their project as `default:<slug>` before the session had named the
 * organisation: a 404 on any deployment whose organisation is not `default`, and a board with no
 * workflows meanwhile (#2395). The page renders at once (on the server too); its requests wait.
 */
const answered = (body: unknown) => new Response(JSON.stringify(body), { status: 200, headers: { "Content-Type": "application/json" } });
const fetched: string[] = [];

beforeEach(() => {
  vi.resetModules();
  fetched.length = 0;
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string) => {
      fetched.push(String(url));
      return answered({ items: [], meta: { has_more: false, next_cursor: null } });
    }),
  );
});
afterEach(() => vi.unstubAllGlobals());

describe("requests wait for the organisation the session reads (#2395)", () => {
  it("sends a project path written while the organisation is held once it is named, on that organisation", async () => {
    const { api, holdOrganisation, qualify, qualifyNow, setCurrentOrg } = await import("@/lib/api");
    holdOrganisation();
    expect(qualifyNow("sourcing")).not.toContain("~");
    const sent = api.workflows("sourcing");
    await new Promise((resolve) => setTimeout(resolve, 20));
    expect(fetched.filter((url) => url.includes("/projects/"))).toEqual([]);
    setCurrentOrg("demo");
    await sent;
    expect(fetched.some((url) => url.includes("/projects/demo:sourcing/workflows"))).toBe(true);
    expect(fetched.some((url) => url.includes("default:"))).toBe(false);
    expect(qualify("sourcing")).toBe("demo:sourcing");
  });

  it("does not wait when nothing holds the organisation (a test, a script, a page without session)", async () => {
    const { api } = await import("@/lib/api");
    await api.workflows("sourcing");
    expect(fetched.some((url) => url.includes("/projects/default:sourcing/workflows"))).toBe(true);
  });

  it("renders the page at once under the session, and its query goes to the organisation it names", async () => {
    const real = await import("@/lib/api");
    vi.spyOn(real.api, "me").mockResolvedValue({ email: "a@b.c", memberships: [] } as never);
    let answer: (value: Awaited<ReturnType<typeof real.api.orgs>>) => void = () => {};
    vi.spyOn(real.api, "orgs").mockReturnValue(new Promise((resolve) => (answer = resolve)));
    const { SessionProvider } = await import("@/lib/session");
    function BoardPage() {
      useQuery({ queryKey: ["workflows", "sourcing"], queryFn: () => real.api.workflows("sourcing") });
      return <p>the board</p>;
    }
    render(
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
        <SessionProvider>
          <BoardPage />
        </SessionProvider>
      </QueryClientProvider>,
    );
    expect(screen.getByText("the board")).toBeInTheDocument();
    await waitFor(() => expect(real.api.orgs).toHaveBeenCalled());
    expect(fetched.filter((url) => url.includes("/projects/"))).toEqual([]);
    await act(async () => answer({ items: [{ slug: "demo", name: "Demo", aliases: [] } as never], meta: { has_more: false, next_cursor: null } }));
    await waitFor(() => expect(fetched.some((url) => url.includes("/projects/demo:sourcing/workflows"))).toBe(true));
    expect(fetched.some((url) => url.includes("default:"))).toBe(false);
  });

  it("lets what waits go when nobody is signed in", async () => {
    const real = await import("@/lib/api");
    vi.spyOn(real.api, "me").mockRejectedValue(new real.ApiError(401, { title: "Not authenticated" }));
    const { SessionProvider } = await import("@/lib/session");
    real.holdOrganisation();
    const sent = real.api.workflows("sourcing").catch(() => null);
    render(
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
        <SessionProvider>
          <p>the page</p>
        </SessionProvider>
      </QueryClientProvider>,
    );
    await sent;
    expect(fetched.some((url) => url.includes("/projects/default:sourcing/workflows"))).toBe(true);
  });
});
