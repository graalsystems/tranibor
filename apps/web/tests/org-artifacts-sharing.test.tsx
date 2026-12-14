// SPDX-License-Identifier: Apache-2.0
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { OrgArtifactsSharingCard } from "@/components/admin/artifacts-sharing";
import { ApiError, api } from "@/lib/api";

/**
 * The organisation's "Sharing artifacts" card on /admin (S95-07, ADR 0295 §10): `all` (the default),
 * `not_restricted` or `off`, saved by its administrator with `PATCH /orgs/{org}`; read-only otherwise.
 */
type Sharing = "all" | "not_restricted" | "off";
const session = vi.hoisted(() => ({ orgs: [] as { slug: string; name: string; artifacts_sharing?: Sharing }[] }));
vi.mock("@/lib/session", () => ({ useSession: () => ({ org: "northwind", orgs: session.orgs }) }));
vi.mock("@/lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/api")>();
  return { ...real, api: { ...real.api, updateOrg: vi.fn() } };
});

function wrap(artifacts_sharing: Sharing | undefined, canEdit = true) {
  session.orgs = [{ slug: "northwind", name: "Northwind", artifacts_sharing }];
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <OrgArtifactsSharingCard org="northwind" canEdit={canEdit} />
    </QueryClientProvider>,
  );
}
const select = () => screen.getByLabelText("Members may share") as HTMLSelectElement;
const saveButton = () => screen.getByRole("button", { name: "Save artifact sharing" }) as HTMLButtonElement;
const meaning = () => screen.getByTestId("org-artifacts-sharing-meaning");

describe("the organisation's Sharing artifacts card", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(api.updateOrg).mockResolvedValue({ slug: "northwind", name: "Northwind" } as never);
  });

  it("shows everything when the organisation never chose, with its three values and nothing to save", () => {
    wrap(undefined);
    expect(select().value).toBe("all");
    expect([...select().options].map((o) => [o.value, o.textContent])).toEqual([
      ["all", "Every artifact"],
      ["not_restricted", "Only versions that are not restricted"],
      ["off", "Nothing"],
    ]);
    expect(saveButton().disabled).toBe(true);
    expect(meaning()).toHaveTextContent("only after a second confirmation that names its restricted sources");
  });

  it("says what each value means before it is saved", () => {
    wrap("all");
    fireEvent.change(select(), { target: { value: "not_restricted" } });
    expect(meaning()).toHaveTextContent("that version is neither shared nor read by anyone else");
    fireEvent.change(select(), { target: { value: "off" } });
    expect(meaning()).toHaveTextContent("Nobody shares an artifact, and nobody reads one that was shared before.");
  });

  it("saves exactly the chosen value", async () => {
    wrap("all");
    fireEvent.change(select(), { target: { value: "off" } });
    fireEvent.click(saveButton());
    await waitFor(() => expect(api.updateOrg).toHaveBeenCalledWith("northwind", { artifacts_sharing: "off" }));
    expect(await screen.findByText("Artifact sharing saved")).toBeTruthy();
  });

  it("shows the stored value and a refusal inline", async () => {
    vi.mocked(api.updateOrg).mockRejectedValue(new ApiError(403, { title: "Forbidden", detail: "its org_admin's choice" }));
    wrap("not_restricted");
    expect(select().value).toBe("not_restricted");
    fireEvent.change(select(), { target: { value: "all" } });
    fireEvent.click(saveButton());
    expect(await screen.findByText(/org_admin/)).toBeTruthy();
  });

  it("is read-only for someone who does not administer the organisation", () => {
    wrap("off", false);
    expect(select().disabled).toBe(true);
    expect(select().value).toBe("off");
    expect(screen.queryByRole("button", { name: "Save artifact sharing" })).toBeNull();
    expect(screen.getByText(/Only an organisation administrator changes this setting/)).toBeTruthy();
  });
});
