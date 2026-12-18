import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { DangerZoneSection } from "@/components/project-settings/danger-zone-section";
import { api } from "@/lib/api";

/**
 * Deleting a project for good from its danger zone (ADR 0313): offered once it is archived, the slug typed out,
 * then back to the projects; what was left outside the platform is said before leaving.
 */
const push = vi.fn();
vi.mock("next/navigation", () => ({ useRouter: () => ({ push, replace: vi.fn() }), usePathname: () => "/p/probe/settings/danger" }));
vi.mock("@/lib/session", () => ({ useSession: () => ({ org: "acme", me: null }) }));
vi.mock("@/lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/api")>();
  return { ...real, api: { ...real.api, project: vi.fn(), eraseProject: vi.fn() } };
});

const erasure = (left: string[] = []) => ({
  slug: "probe", work_items: 3, runs: 2, artifacts: 1, cost_lines_kept: 4, secrets: 0,
  knowledge_grants: 0, artifact_shares: 0, event_rules_disabled: 0, left_in_place: left,
});

function zone() {
  return render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <DangerZoneSection slug="probe" />
    </QueryClientProvider>,
  );
}

async function eraseTyping(text: string) {
  fireEvent.click(await screen.findByRole("button", { name: "Delete for good" }));
  fireEvent.change(screen.getByLabelText(/^Type probe to confirm/), { target: { value: text } });
  return screen.getByRole("button", { name: "Delete the project for good" });
}

beforeEach(() => {
  push.mockReset();
  vi.mocked(api.eraseProject).mockReset();
  vi.mocked(api.project).mockResolvedValue({ id: "p1", slug: "probe", name: "Probe", status: "archived" } as never);
});

describe("deleting a project for good", () => {
  it("is not offered before the project is archived", async () => {
    vi.mocked(api.project).mockResolvedValue({ id: "p1", slug: "probe", name: "Probe", status: "active" } as never);
    zone();
    await waitFor(() => expect(api.project).toHaveBeenCalled());
    await waitFor(() => expect(screen.getByRole("button", { name: "Delete for good" })).toBeDisabled());
  });

  it("waits for the slug typed out, erases, and goes back to the projects", async () => {
    vi.mocked(api.eraseProject).mockResolvedValue(erasure() as never);
    zone();
    await waitFor(() => expect(screen.getByRole("button", { name: "Delete for good" })).toBeEnabled());
    expect(await eraseTyping("prob")).toBeDisabled();
    fireEvent.change(screen.getByLabelText(/^Type probe to confirm/), { target: { value: "probe" } });
    fireEvent.click(screen.getByRole("button", { name: "Delete the project for good" }));
    await waitFor(() => expect(api.eraseProject).toHaveBeenCalledWith("probe", "probe"));
    await waitFor(() => expect(push).toHaveBeenCalledWith("/projects"));
  });

  it("says what was left outside the platform instead of leaving at once", async () => {
    vi.mocked(api.eraseProject).mockResolvedValue(erasure(["the model gateway's team for this project"]) as never);
    zone();
    await waitFor(() => expect(screen.getByRole("button", { name: "Delete for good" })).toBeEnabled());
    fireEvent.click(await eraseTyping("probe"));
    expect(await screen.findByTestId("project-erased")).toHaveTextContent("the model gateway's team for this project");
    expect(push).not.toHaveBeenCalled();
  });
});
