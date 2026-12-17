// SPDX-License-Identifier: Apache-2.0
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { OrgArtifactsRecordsCard } from "@/components/admin/artifacts-records";
import { ApiError, api } from "@/lib/api";

/** The organisation's "Records of pages" card on /admin/artifacts (S97-09e, ADR 0314 §6): `off` (the default) or `on`. */
type Records = "on" | "off";
const session = vi.hoisted(() => ({ orgs: [] as { slug: string; name: string; artifacts_records?: Records }[] }));
vi.mock("@/lib/session", () => ({ useSession: () => ({ org: "northwind", orgs: session.orgs }) }));
vi.mock("@/lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/api")>();
  return { ...real, api: { ...real.api, updateOrg: vi.fn() } };
});

function wrap(artifacts_records: Records | undefined, canEdit = true) {
  session.orgs = [{ slug: "northwind", name: "Northwind", artifacts_records }];
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <OrgArtifactsRecordsCard org="northwind" canEdit={canEdit} />
    </QueryClientProvider>,
  );
}
const select = () => screen.getByLabelText("Pages reach their records") as HTMLSelectElement;
const meaning = () => screen.getByTestId("org-artifacts-records-meaning");

describe("the organisation's Records of pages card", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(api.updateOrg).mockResolvedValue({ slug: "northwind", name: "Northwind" } as never);
  });

  it("is off when the organisation never chose, and always says what turning it on leaves open", () => {
    wrap(undefined);
    expect(select().value).toBe("off");
    expect([...select().options].map((o) => [o.value, o.textContent])).toEqual([
      ["off", "No"],
      ["on", "Yes"],
    ]);
    expect(meaning()).toHaveTextContent("each says that records are not available here");
    const risk = screen.getByTestId("org-artifacts-records-risk");
    expect(risk).toHaveTextContent("WebRTC data channel");
    expect(risk).toHaveTextContent("no browser blocks it yet");
    fireEvent.change(select(), { target: { value: "on" } });
    expect(meaning()).toHaveTextContent("once the owner has opened that version");
  });

  it("saves `on` and says it is saved", async () => {
    wrap("off");
    expect(screen.getByRole("button", { name: "Save" })).toBeDisabled();
    fireEvent.change(select(), { target: { value: "on" } });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(api.updateOrg).toHaveBeenCalledWith("northwind", { artifacts_records: "on" }));
    expect(await screen.findByText("Saved")).toBeInTheDocument();
  });

  it("shows a refusal inline", async () => {
    vi.mocked(api.updateOrg).mockRejectedValue(new ApiError(403, { title: "Forbidden", detail: "its org_admin's choice" }));
    wrap("on");
    fireEvent.change(select(), { target: { value: "off" } });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(await screen.findByText(/its org_admin's choice/)).toBeInTheDocument();
  });

  it("is read-only for someone who does not administer the organisation", () => {
    wrap("on", false);
    expect(select().value).toBe("on");
    expect(select().disabled).toBe(true);
    expect(screen.queryByRole("button", { name: "Save" })).toBeNull();
    expect(screen.getByText(/Only an organisation administrator changes this setting/)).toBeInTheDocument();
  });
});
