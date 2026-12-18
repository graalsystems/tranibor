// SPDX-License-Identifier: Apache-2.0
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { OrgArtifactsPagesCard } from "@/components/admin/artifacts-pages";
import { ApiError, api } from "@/lib/api";

/** The organisation's "Web pages and diagrams" card on /admin/artifacts (S95-15, ADR 0301 point 11): `not_sourced` (the default), `all` or `off`. */
type Pages = "all" | "not_sourced" | "off";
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
const select = () => screen.getByLabelText("What runs in the console") as HTMLSelectElement;
const meaning = () => screen.getByTestId("org-artifacts-pages-meaning");

describe("the organisation's Web pages and diagrams card", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(api.updateOrg).mockResolvedValue({ slug: "northwind", name: "Northwind" } as never);
    vi.mocked(api.edition).mockResolvedValue({ pages: { available: true } } as never);
  });

  it("runs what names no source when the organisation never chose, and says what the wider choice lets out", () => {
    wrap(undefined);
    expect(select().value).toBe("not_sourced");
    expect([...select().options].map((o) => [o.value, o.textContent])).toEqual([
      ["not_sourced", "Run what was written from the discussion alone"],
      ["all", "Also run what was written from sources"],
      ["off", "Never run"],
    ]);
    expect(meaning()).toHaveTextContent("What a step of a workflow wrote counts as made from a source");
    fireEvent.change(select(), { target: { value: "all" } });
    expect(meaning()).toHaveTextContent("A page that runs can send out what it shows, and no browser prevents it");
    expect(meaning()).toHaveTextContent("What was written after restricted content or a file was read still never runs");
  });

  it("says that a report opens whatever is chosen, since nothing of the model runs in its page (S97-06)", () => {
    for (const setting of ["off", "not_sourced", "all"] as const) {
      wrap(setting);
      expect(screen.getByTestId("org-artifacts-pages-reports")).toHaveTextContent(
        "A report is not a page a model wrote: the platform draws it from its figures and runs none of its code, so it opens for whoever may read it, whatever is chosen here.",
      );
      document.body.innerHTML = "";
    }
  });

  it("saves `off` and nothing else, and says it is saved", async () => {
    wrap("all");
    fireEvent.change(select(), { target: { value: "off" } });
    expect(meaning()).toHaveTextContent("Nobody runs a page or sees a diagram drawn");
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(api.updateOrg).toHaveBeenCalledWith("northwind", { artifacts_pages: "off" }));
    expect(await screen.findByText("Saved")).toBeInTheDocument();
  });

  it("shows a refusal inline", async () => {
    vi.mocked(api.updateOrg).mockRejectedValue(new ApiError(403, { title: "Forbidden", detail: "its org_admin's choice" }));
    wrap("off");
    fireEvent.change(select(), { target: { value: "all" } });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(await screen.findByText(/its org_admin's choice/)).toBeInTheDocument();
  });

  it("says that nothing runs where the deployment declares no host, whatever is chosen", async () => {
    vi.mocked(api.edition).mockResolvedValue({ pages: { available: false, reason: "no_content_origin" } } as never);
    wrap("all");
    expect(await screen.findByText(/This deployment declares no host for pages/)).toBeInTheDocument();
  });

  it("is read-only for someone who does not administer the organisation", () => {
    wrap("off", false);
    expect(select().disabled).toBe(true);
    expect(screen.queryByRole("button", { name: "Save" })).toBeNull();
    expect(screen.getByText(/Only an organisation administrator changes this setting/)).toBeInTheDocument();
  });
});
