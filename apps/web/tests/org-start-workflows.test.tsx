import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { OrgStartWorkflowsCard } from "@/components/admin/start-workflows";
import { ApiError, api } from "@/lib/api";

/**
 * The organisation's "Starting workflows from a discussion" card on /admin (S63-60, ADR 0158 amended):
 * `person` (default) or `bound`, saved by its administrator with `PATCH /orgs/{org}`; read-only otherwise.
 */
const session = vi.hoisted(() => ({ orgs: [] as { slug: string; name: string; start_workflows?: "person" | "bound" }[] }));
vi.mock("@/lib/session", () => ({ useSession: () => ({ org: "northwind", orgs: session.orgs }) }));
vi.mock("@/lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/api")>();
  return { ...real, api: { ...real.api, updateOrg: vi.fn() } };
});

function wrap(start_workflows: "person" | "bound" | undefined, canEdit = true) {
  session.orgs = [{ slug: "northwind", name: "Northwind", start_workflows }];
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <OrgStartWorkflowsCard org="northwind" canEdit={canEdit} />
    </QueryClientProvider>,
  );
}

const select = () => screen.getByLabelText("Who a discussion may start for") as HTMLSelectElement;
const save = () => fireEvent.click(screen.getByRole("button", { name: "Save starting workflows" }));

describe("the organisation's Starting workflows card", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(api.updateOrg).mockResolvedValue({ slug: "northwind", name: "Northwind" } as never);
  });

  it("shows person when the organisation never chose, with nothing to save", () => {
    wrap(undefined);
    expect(select().value).toBe("person");
    expect([...select().options].map((o) => o.value)).toEqual(["person", "bound"]);
    expect((screen.getByRole("button", { name: "Save starting workflows" }) as HTMLButtonElement).disabled).toBe(true);
  });

  it("saves exactly the chosen value and says what it means", async () => {
    wrap("person");
    fireEvent.change(select(), { target: { value: "bound" } });
    expect(screen.getByTestId("org-start-workflows-meaning")).toHaveTextContent("only through a need");
    save();
    await waitFor(() => expect(api.updateOrg).toHaveBeenCalledWith("northwind", { start_workflows: "bound" }));
    expect(await screen.findByText("Starting workflows saved")).toBeTruthy();
  });

  it("shows a refusal inline", async () => {
    vi.mocked(api.updateOrg).mockRejectedValue(new ApiError(403, { title: "Forbidden", detail: "its org_admin's choice" }));
    wrap("bound");
    fireEvent.change(select(), { target: { value: "person" } });
    save();
    expect(await screen.findByText(/org_admin|Forbidden/)).toBeTruthy();
  });

  it("is read-only for someone who does not administer the organisation", () => {
    wrap("bound", false);
    expect(select().disabled).toBe(true);
    expect(select().value).toBe("bound");
    expect(screen.queryByRole("button", { name: "Save starting workflows" })).toBeNull();
    expect(screen.getByText(/Only an organisation administrator changes this setting/)).toBeTruthy();
  });
});
