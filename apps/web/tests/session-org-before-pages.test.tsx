// SPDX-License-Identifier: Apache-2.0
import { QueryClient, QueryClientProvider, useQuery } from "@tanstack/react-query";
import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const route = { current: "/p/sourcing/board" };
vi.mock("next/navigation", () => ({ usePathname: () => route.current }));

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
  route.current = "/p/sourcing/board";
  window.localStorage.clear();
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

/**
 * The same, for an organisation's own routes: the pages and the shell write them from the session's
 * `org`, which is the starting one until the session names the person's. They were sent as written:
 * 403 and 404 on `/api/v1/orgs/default/…` at every full load.
 */
describe("an organisation's routes wait for the organisation the session reads", () => {
  const named = { items: [{ slug: "demo", name: "Demo", aliases: [] } as never], meta: { has_more: false, next_cursor: null } };
  const orgRoutes = () => fetched.filter((url) => /\/orgs\/[^/?]+\/|[?&]org=/.test(url));

  async function underTheSession(listed: typeof named) {
    const real = await import("@/lib/api");
    vi.spyOn(real.api, "me").mockResolvedValue({ email: "a@b.c", memberships: [] } as never);
    let answer: (value: Awaited<ReturnType<typeof real.api.orgs>>) => void = () => {};
    vi.spyOn(real.api, "orgs").mockReturnValue(new Promise((resolve) => (answer = resolve)));
    const { SessionProvider, useSession } = await import("@/lib/session");
    function Page() {
      const { org } = useSession();
      useQuery({ queryKey: ["agents", org], queryFn: () => real.api.agents(org) });
      // A route that names the organisation in its query string, and one that takes the default itself.
      useQuery({ queryKey: ["notice-channels", org], queryFn: () => real.api.myNoticeChannels(org) });
      useQuery({ queryKey: ["projects", org], queryFn: () => real.api.projects(org) });
      return <p>the page</p>;
    }
    render(
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
        <SessionProvider>
          <Page />
        </SessionProvider>
      </QueryClientProvider>,
    );
    await waitFor(() => expect(real.api.orgs).toHaveBeenCalled());
    expect(screen.getByText("the page")).toBeInTheDocument();
    await new Promise((resolve) => setTimeout(resolve, 20));
    expect(orgRoutes()).toEqual([]);
    await act(async () => answer(listed));
  }

  it("sends none before the organisation is named, then each once, to that organisation", async () => {
    await underTheSession(named);
    await waitFor(() => expect(orgRoutes()).toHaveLength(3));
    await new Promise((resolve) => setTimeout(resolve, 20));
    expect(orgRoutes()).toHaveLength(3);
    expect(orgRoutes().filter((url) => url.includes("default"))).toEqual([]);
    expect(orgRoutes().every((url) => url.includes("demo"))).toBe(true);
  });

  it("sends the starting organisation's own routes when it is the person's", async () => {
    await underTheSession({ ...named, items: [{ slug: "default", name: "Default", aliases: [] } as never] });
    await waitFor(() => expect(orgRoutes()).toHaveLength(3));
    expect(orgRoutes().every((url) => url.includes("default"))).toBe(true);
  });

  it("sends none for a person who is not signed in: they have no organisation", async () => {
    const real = await import("@/lib/api");
    vi.spyOn(real.api, "me").mockRejectedValue(new real.ApiError(401, { title: "Not authenticated" }));
    const { SessionProvider } = await import("@/lib/session");
    real.holdOrganisation();
    const sent = real.api.agents("default").catch((error: unknown) => (error as { status: number }).status);
    render(
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
        <SessionProvider>
          <p>the page</p>
        </SessionProvider>
      </QueryClientProvider>,
    );
    await waitFor(() => expect(screen.queryByText("the page")).not.toBeInTheDocument());
    await expect(sent).resolves.toBe(401);
    expect(orgRoutes()).toEqual([]);
  });

  it("sends them after a while when the session gets no answer, as a project path is", async () => {
    vi.useFakeTimers();
    try {
      const { api, holdOrganisation } = await import("@/lib/api");
      holdOrganisation();
      const sent = api.agents("default");
      await vi.advanceTimersByTimeAsync(14_000);
      expect(orgRoutes()).toEqual([]);
      await vi.advanceTimersByTimeAsync(2_000);
      await sent;
      expect(orgRoutes().some((url) => url.includes("/orgs/default/agents"))).toBe(true);
    } finally {
      vi.useRealTimers();
    }
  });

  it("does not hold another organisation's route", async () => {
    const { api, holdOrganisation } = await import("@/lib/api");
    holdOrganisation();
    await api.agents("elsewhere");
    await api.agents("default-two");
    expect(orgRoutes()).toHaveLength(2);
  });
});

describe("what was written for the starting organisation is never left hanging", () => {
  const both = {
    items: [
      { slug: "default", name: "Default", aliases: [] } as never,
      { slug: "other", name: "Other", aliases: [] } as never,
    ],
    meta: { has_more: false, next_cursor: null },
  };

  /** A page under the session, reading an organisation's route as the console's do (a retry, as theirs). */
  async function page() {
    const real = await import("@/lib/api");
    const { SessionProvider, useSession } = await import("@/lib/session");
    function Page() {
      const { org, selectOrg } = useSession();
      const read = useQuery({ queryKey: ["x", org], queryFn: () => real.api.agents(org) });
      return (
        <>
          <p>
            {org}: {read.status}
            {read.error instanceof real.ApiError ? ` ${read.error.status}` : ""}
          </p>
          <button onClick={() => selectOrg("default")}>switch</button>
          <button onClick={() => void read.refetch()}>again</button>
        </>
      );
    }
    // The console's own retry rule, without its delay.
    const client = new QueryClient({ defaultOptions: { queries: { retry: real.retryRead, retryDelay: 5 } } });
    render(
      <QueryClientProvider client={client}>
        <SessionProvider>
          <Page />
        </SessionProvider>
      </QueryClientProvider>,
    );
    return real;
  }
  const agentsOf = (org: string) => fetched.filter((url) => url.includes(`/orgs/${org}/agents`));

  it("reads the starting organisation when the person switches to it from the remembered one", async () => {
    window.localStorage.setItem("tranibor.org", "other");
    const real = await import("@/lib/api");
    vi.spyOn(real.api, "me").mockResolvedValue({ email: "a@b.c", memberships: [] } as never);
    vi.spyOn(real.api, "orgs").mockResolvedValue(both as never);
    await page();
    await screen.findByText("other: success");
    expect(agentsOf("default")).toEqual([]);

    fireEvent.click(screen.getByText("switch"));
    await screen.findByText("default: success");
    expect(agentsOf("default")).not.toEqual([]);
  });

  it("answers a signed-out person as the server would, and asks again after a sign-in without a page load", async () => {
    // The embedded component draws signed out, and signs in through a popup.
    route.current = "/embed/assistants/default/helper";
    const real = await import("@/lib/api");
    vi.spyOn(real.api, "me").mockRejectedValue(new real.ApiError(401, { title: "Not authenticated" }));
    await page();
    await screen.findByText("default: error 401");
    await new Promise((resolve) => setTimeout(resolve, 30));
    expect(agentsOf("default")).toEqual([]);

    // Signed in now: the person's organisation is the starting one.
    fireEvent.click(screen.getByText("again"));
    await screen.findByText("default: success");
    expect(agentsOf("default")).toHaveLength(1);
  });

  it("refuses, rather than keeps, a write written for an organisation that is not the person's", async () => {
    const { api, holdOrganisation, setCurrentOrg } = await import("@/lib/api");
    holdOrganisation();
    const sent = api.updateOrg("default", { name: "Renamed" }).then(
      () => "sent",
      (error: unknown) => (error as { status: number }).status,
    );
    setCurrentOrg("other");
    await expect(sent).resolves.toBe(409);
    expect(fetched).toEqual([]);
  });
});

describe("the console's retry rule", () => {
  it("retries a failed read once, and a 401 never", async () => {
    const { ApiError } = await import("@/lib/api");
    const { Providers } = await import("@/app/providers");
    const { useQueryClient } = await import("@tanstack/react-query");
    vi.spyOn((await import("@/lib/api")).api, "me").mockReturnValue(new Promise(() => {}));
    let retry: unknown;
    function Probe() {
      retry = useQueryClient().getDefaultOptions().queries?.retry;
      return null;
    }
    render(
      <Providers>
        <Probe />
      </Providers>,
    );
    const rule = retry as (failures: number, error: unknown) => boolean;
    expect(rule(0, new ApiError(500, {}))).toBe(true);
    expect(rule(1, new ApiError(500, {}))).toBe(false);
    expect(rule(0, new ApiError(401, {}))).toBe(false);
  });
});
