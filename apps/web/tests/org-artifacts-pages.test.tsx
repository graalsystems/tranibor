// SPDX-License-Identifier: Apache-2.0
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { OrgArtifactsPagesCard } from "@/components/admin/artifacts-pages";
import { ApiError, api } from "@/lib/api";

/** The organisation's "Running pages" card on /admin (S95-15, ADR 0296 point 11): `on` (the default) or `off`. */
type Pages = "on" | "off";
const session = vi.hoisted(() => ({ orgs: [] as { slug: string; name: string; artifacts_pages?: Pages }[] }));
vi.mock("@/lib/session", () => ({ useSession: () => ({ org: "northwind", orgs: session.orgs }) }));
vi.mock("@/lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/api")>();
  return { ...real, api: { ...real.api, updateOrg: vi.fn(), edition: vi.fn() } };
});

function wrap(artifacts_pages: Pages | undefined, canEdit = true) {
  session.orgs = [{ slug: "northwind", name: "Northwind", artifacts_pages }];
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <OrgArtifactsPagesCard org="northwind" canEdit={canEdit} />
    </QueryClientProvider>,
  );
}
const select = () => screen.getByLabelText("Pages and diagrams") as HTMLSelectElement;
const meaning = () => screen.getByTestId("org-artifacts-pages-meaning");

describe("the organisation's Running pages card", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(api.updateOrg).mockResolvedValue({ slug: "northwind", name: "Northwind" } as never);
    vi.mocked(api.edition).mockResolvedValue({ pages: { available: true } } as never);
  });

  it("runs pages when the organisation never chose, and says which never run and why", () => {
    wrap(undefined);
    expect(select().value).toBe("on");
    expect([...select().options].map((o) => [o.value, o.textContent])).toEqual([
      ["on", "Run in the console"],
      ["off", "Never run"],
    ]);
    expect(meaning()).toHaveTextContent("One written after a restricted read or a file read never runs");
    expect(meaning()).toHaveTextContent("no browser can stop a page that runs from sending out what it shows");
  });

  it("saves `off` and nothing else, and says it is saved", async () => {
    wrap("on");
    fireEvent.change(select(), { target: { value: "off" } });
    expect(meaning()).toHaveTextContent("Nobody runs a page or sees a diagram drawn");
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(api.updateOrg).toHaveBeenCalledWith("northwind", { artifacts_pages: "off" }));
    expect(await screen.findByText("Saved")).toBeInTheDocument();
  });

  it("shows a refusal inline", async () => {
    vi.mocked(api.updateOrg).mockRejectedValue(new ApiError(403, { title: "Forbidden", detail: "its org_admin's choice" }));
    wrap("off");
    fireEvent.change(select(), { target: { value: "on" } });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(await screen.findByText(/its org_admin's choice/)).toBeInTheDocument();
  });

  it("says that nothing runs where the deployment declares no host, whatever is chosen", async () => {
    vi.mocked(api.edition).mockResolvedValue({ pages: { available: false, reason: "no_content_origin" } } as never);
    wrap("on");
    expect(await screen.findByText(/This deployment declares no host for pages/)).toBeInTheDocument();
  });

  it("is read-only for someone who does not administer the organisation", () => {
    wrap("off", false);
    expect(select().disabled).toBe(true);
    expect(screen.queryByRole("button", { name: "Save" })).toBeNull();
    expect(screen.getByText(/Only an organisation administrator changes this setting/)).toBeInTheDocument();
  });
});
