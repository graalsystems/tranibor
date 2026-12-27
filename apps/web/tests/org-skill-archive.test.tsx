// SPDX-License-Identifier: Apache-2.0
/** A skill of the organisation is withdrawn from its page, and brought back (S109-13). */
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { SkillView } from "@/components/skills/skill-view";
import { api } from "@/lib/api";

const session = vi.hoisted(() => ({ role: "org_admin" }));
vi.mock("next/navigation", () => ({ usePathname: () => "/skills/release-line", useRouter: () => ({ push: vi.fn() }) }));
vi.mock("@/lib/session", () => ({
  useSession: () => ({ org: "acme", orgs: [{ slug: "acme" }], me: { email: "ana@acme.test", memberships: [{ org: "acme", role: session.role }] } }),
}));
vi.mock("@/lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/api")>();
  return { ...real, api: { ...real.api, skill: vi.fn(), skillVersion: vi.fn(), updateSkill: vi.fn() } };
});

const skill = (status: string) => ({ slug: "release-line", description: "", status, latest_version: 1, versions: [{ version: 1 }], used_by: ["porter@1"] }) as never;
const show = () =>
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <SkillView slug="release-line" />
    </QueryClientProvider>,
  );

beforeEach(() => {
  vi.clearAllMocks();
  session.role = "org_admin";
  vi.mocked(api.skill).mockResolvedValue(skill("active"));
  vi.mocked(api.skillVersion).mockResolvedValue({ version: 1, digest: `sha256:${"a".repeat(64)}`, files: { "SKILL.md": "x" }, findings: [], risk: "low", review_status: "approved" } as never);
  vi.mocked(api.updateSkill).mockImplementation(async (_org, _slug, status) => skill(status));
});

describe("a skill of the organisation (S109-13)", () => {
  it("is archived by an administrator, says what that changes, and comes back", async () => {
    show();
    fireEvent.click(await screen.findByRole("button", { name: "Archive" }));
    expect(await screen.findByText(/An agent already published with it keeps it/)).toBeInTheDocument();
    expect(screen.getByText("Archived")).toBeInTheDocument();
    expect(api.updateSkill).toHaveBeenLastCalledWith("acme", "release-line", "archived");
    fireEvent.click(screen.getByRole("button", { name: "Bring back" }));
    await waitFor(() => expect(screen.queryByText("Archived")).not.toBeInTheDocument());
    expect(api.updateSkill).toHaveBeenLastCalledWith("acme", "release-line", "active");
  });

  it("says why it could not be archived, and stays as it was", async () => {
    vi.mocked(api.updateSkill).mockRejectedValue(new Error("archiving a skill needs the org_admin role"));
    show();
    fireEvent.click(await screen.findByRole("button", { name: "Archive" }));
    expect(await screen.findByText(/needs the org_admin role/)).toBeInTheDocument();
    expect(screen.queryByText("Archived")).not.toBeInTheDocument();
  });

  it("offers nothing of it to a member, who still reads that it is archived", async () => {
    session.role = "member";
    vi.mocked(api.skill).mockResolvedValue(skill("archived"));
    show();
    expect(await screen.findByText("Archived")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Archive|Bring back/ })).not.toBeInTheDocument();
  });
});
