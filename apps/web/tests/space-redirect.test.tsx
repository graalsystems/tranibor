// SPDX-License-Identifier: Apache-2.0
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import { Suspense } from "react";
import { act } from "react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import ProjectLayout from "@/app/p/[slug]/layout";
import { isActiveEntry, NAV, scopeOf } from "@/components/shell/navigation";
import { api } from "@/lib/api";
import { spaceRedirect } from "@/lib/spaces";

/**
 * A member's space is never a project (S105-10, ADR 0348 §5): `/p/personal-…` leads to My space, except the pages
 * the API serves for a space and its notices link to (a work item, a run, an action), which stay where they are,
 * under My space's trail and in the organisation's navigation.
 */
const where = vi.hoisted(() => ({ pathname: "/p/personal-0123456789ab" }));
const redirect = vi.hoisted(() =>
  vi.fn((to: string) => {
    throw new Error(`redirect:${to}`);
  }),
);
vi.mock("next/navigation", () => ({ usePathname: () => where.pathname, redirect }));
vi.mock("@/lib/live", () => ({ keyNames: () => [], useLiveRefresh: () => undefined }));
vi.mock("@/lib/use-recents", () => ({ useRecordVisit: () => undefined }));
vi.mock("@/lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/api")>();
  return { ...real, api: { ...real.api, project: vi.fn() } };
});

const SPACE = "personal-0123456789ab";

async function open(pathname: string, slug: string) {
  where.pathname = pathname;
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  let thrown: unknown = null;
  const params = Promise.resolve({ slug });
  try {
    await act(async () => {
      render(
        <QueryClientProvider client={client}>
          <Suspense fallback={null}>
            <ProjectLayout params={params}>
              <p>page</p>
            </ProjectLayout>
          </Suspense>
        </QueryClientProvider>,
      );
    });
  } catch (error) {
    thrown = error;
  }
  return thrown;
}

beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(api.project).mockResolvedValue({ slug: "billing-api", name: "Billing API" } as never);
});

describe("the project frame of a space", () => {
  it("leads every section of a space to My space", async () => {
    for (const path of ["", "/board", "/settings/danger", "/members", "/items", "/items/new", "/runs"]) {
      redirect.mockClear();
      await open(`/p/${SPACE}${path}`, SPACE);
      expect(redirect, path).toHaveBeenCalledWith("/space");
    }
    expect(api.project).not.toHaveBeenCalled();
  });

  it("keeps a space's work item, run and action where notices link, under My space's trail", async () => {
    for (const path of ["/items/w1", "/runs/r1", "/actions/a1"]) {
      await open(`/p/${SPACE}${path}`, SPACE);
      expect(redirect, path).not.toHaveBeenCalled();
    }
    expect(screen.getAllByText("page").length).toBeGreaterThan(0);
    expect(screen.queryByText("Projects")).toBeNull();
    expect(api.project).not.toHaveBeenCalled();
  });

  it("leaves a team project alone", async () => {
    await open("/p/billing-api/board", "billing-api");
    expect(redirect).not.toHaveBeenCalled();
    expect(api.project).toHaveBeenCalledWith("billing-api");
  });
});

describe("where a space's pages are in the navigation", () => {
  it("says the redirect from its path alone", () => {
    expect(spaceRedirect(SPACE, `/p/${SPACE}`)).toBe("/space");
    expect(spaceRedirect(SPACE, `/p/${SPACE}/items/w1`)).toBeNull();
    expect(spaceRedirect(SPACE, `/p/${SPACE}/items/new`)).toBe("/space");
    expect(spaceRedirect("billing-api", "/p/billing-api/settings")).toBeNull();
  });

  it("puts My space right after Home, and a space's work item in it rather than in Projects", () => {
    expect(NAV.slice(0, 2).map((entry) => entry.href)).toEqual(["/", "/space"]);
    const path = `/p/${SPACE}/items/w1`;
    expect(scopeOf(path)).toEqual({ kind: "org" });
    expect(NAV.filter((entry) => isActiveEntry(entry.href, path)).map((entry) => entry.href)).toEqual(["/space"]);
    expect(isActiveEntry("/projects", "/p/billing-api/board")).toBe(true);
    expect(isActiveEntry("/space", "/space/automations")).toBe(true);
  });
});
