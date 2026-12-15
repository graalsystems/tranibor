import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { OrgPersonalAiAccountsCard } from "@/components/admin/personal-ai-accounts";
import { ApiError, api } from "@/lib/api";

/**
 * The organisation's "Personal AI accounts" card on /admin (ADR 0303 §3): whether a member's own subscription
 * serves projects, saved by its administrator with `PATCH /orgs/{org}`; read-only otherwise.
 */
type Switch = "unmasked_projects" | "every_project" | null;
const session = vi.hoisted(() => ({ orgs: [] as { slug: string; name: string; project_subscriptions?: string | null }[] }));
vi.mock("@/lib/session", () => ({ useSession: () => ({ org: "northwind", orgs: session.orgs }) }));
vi.mock("@/lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/api")>();
  return { ...real, api: { ...real.api, updateOrg: vi.fn() } };
});

function wrap(project_subscriptions: Switch | undefined, canEdit = true) {
  session.orgs = [{ slug: "northwind", name: "Northwind", project_subscriptions }];
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <OrgPersonalAiAccountsCard org="northwind" canEdit={canEdit} />
    </QueryClientProvider>,
  );
}

const select = () => screen.getByLabelText("Personal accounts in projects") as HTMLSelectElement;
const button = () => screen.getByRole("button", { name: "Save personal accounts" }) as HTMLButtonElement;
const meaning = () => screen.getByTestId("org-personal-ai-accounts-meaning");

describe("the organisation's Personal AI accounts card", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(api.updateOrg).mockResolvedValue({ slug: "northwind", name: "Northwind" } as never);
  });

  it("is off when the organisation never chose, with nothing to save", () => {
    wrap(undefined);
    expect(select().value).toBe("");
    expect([...select().options].map((o) => o.value)).toEqual(["", "unmasked_projects", "every_project"]);
    expect(meaning()).toHaveTextContent("use the organisation's gateway");
    expect(button().disabled).toBe(true);
  });

  it("saves the chosen value after saying that nothing masks secrets any more", async () => {
    wrap(null);
    fireEvent.change(select(), { target: { value: "every_project" } });
    expect(meaning()).toHaveTextContent("with no masking of secrets or personal data and no spend counted here");
    fireEvent.click(button());
    await waitFor(() => expect(api.updateOrg).toHaveBeenCalledWith("northwind", { project_subscriptions: "every_project" }));
    expect(await screen.findByText("Personal accounts saved")).toBeTruthy();
  });

  it("turns it off again with null", async () => {
    wrap("unmasked_projects");
    expect(select().value).toBe("unmasked_projects");
    fireEvent.change(select(), { target: { value: "" } });
    fireEvent.click(button());
    await waitFor(() => expect(api.updateOrg).toHaveBeenCalledWith("northwind", { project_subscriptions: null }));
  });

  it("shows a refusal inline", async () => {
    vi.mocked(api.updateOrg).mockRejectedValue(new ApiError(403, { title: "Forbidden", detail: "its org_admin's choice" }));
    wrap(null);
    fireEvent.change(select(), { target: { value: "unmasked_projects" } });
    fireEvent.click(button());
    expect(await screen.findByText(/org_admin|Forbidden/)).toBeTruthy();
    expect(screen.queryByText("Personal accounts saved")).toBeNull();
  });

  it("is read-only for someone who does not administer the organisation", () => {
    wrap("every_project", false);
    expect(select().disabled).toBe(true);
    expect(select().value).toBe("every_project");
    expect(screen.queryByRole("button", { name: "Save personal accounts" })).toBeNull();
  });
});
