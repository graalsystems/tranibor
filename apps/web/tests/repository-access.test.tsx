import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { renderHook, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { describe, expect, it, vi } from "vitest";
import { useRepositoryAccess } from "@/components/project-settings/repository-access";
import { api } from "@/lib/api";

vi.mock("@/lib/session", () => ({ useSession: () => ({ org: "acme" }) }));
vi.mock("@/lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/api")>();
  return {
    ...real,
    api: {
      ...real.api,
      githubStatus: vi.fn(),
      githubRepositories: vi.fn(),
    },
  };
});

const installations = [
  { id: 1, account_login: "acme", suspended: false, claimed: true },
  { id: 2, account_login: "gone", suspended: true, claimed: true },
];

function wrap({ children }: { children: ReactNode }) {
  return (
    <QueryClientProvider client={new QueryClient()}>
      {children}
    </QueryClientProvider>
  );
}

function given(configured: boolean) {
  vi.mocked(api.githubStatus).mockResolvedValue({
    configured,
    installations,
  } as never);
  vi.mocked(api.githubRepositories).mockResolvedValue({
    items: [{ full_name: "acme/App", private: true, installation_id: 1 }],
    meta: { next_cursor: null, has_more: false },
  } as never);
}

describe("useRepositoryAccess", () => {
  it("says what the App does with each repository", async () => {
    given(true);
    const { result } = renderHook(
      () => useRepositoryAccess(["acme/app", "acme/agents", "gone/x", "new/y"]),
      { wrapper: wrap },
    );
    await waitFor(() => expect(result.current("acme/app")).toBe("visible"));
    expect(result.current("acme/agents")).toBe("hidden");
    expect(result.current("gone/x")).toBe("notInstalled");
    expect(result.current("new/y")).toBe("notInstalled");
  });

  it("is unknown while the repositories load", async () => {
    given(true);
    vi.mocked(api.githubRepositories).mockReturnValue(new Promise(() => {}));
    const { result } = renderHook(() => useRepositoryAccess(["acme/app"]), {
      wrapper: wrap,
    });
    await waitFor(() => expect(result.current("acme/app")).toBe("unknown"));
  });

  it("is null when the App is not configured, and asks nothing", async () => {
    vi.mocked(api.githubRepositories).mockClear();
    given(false);
    const { result } = renderHook(() => useRepositoryAccess(["acme/app"]), {
      wrapper: wrap,
    });
    await waitFor(() => expect(api.githubStatus).toHaveBeenCalled());
    await new Promise((r) => setTimeout(r, 20));
    expect(result.current("acme/app")).toBeNull();
    expect(api.githubRepositories).not.toHaveBeenCalled();
  });

  it("collapses duplicates, whatever their case, into one request", async () => {
    vi.mocked(api.githubRepositories).mockClear();
    given(true);
    const { result } = renderHook(
      () => useRepositoryAccess(["acme/app", "ACME/App"]),
      { wrapper: wrap },
    );
    await waitFor(() => expect(result.current("ACME/APP")).toBe("visible"));
    expect(api.githubRepositories).toHaveBeenCalledTimes(1);
  });
});
