// SPDX-License-Identifier: Apache-2.0
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { OrgAutomationsCard } from "@/components/admin/automations";
import { ApiError, api } from "@/lib/api";

/** The organisation's "Automations" card on /admin/automations (S102-10, ADR 0334 §8): `off` (the default) or `on`. */
type Setting = "on" | "off";
const session = vi.hoisted(() => ({ orgs: [] as { slug: string; name: string; automations?: Setting | string }[] }));
vi.mock("@/lib/session", () => ({ useSession: () => ({ org: "northwind", orgs: session.orgs }) }));
vi.mock("@/lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/api")>();
  return { ...real, api: { ...real.api, updateOrg: vi.fn() } };
});

function wrap(automations: Setting | string | undefined, canEdit = true) {
  session.orgs = [{ slug: "northwind", name: "Northwind", automations }];
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <OrgAutomationsCard org="northwind" canEdit={canEdit} />
    </QueryClientProvider>,
  );
}
const select = () => screen.getByLabelText("Recipes may call connectors") as HTMLSelectElement;
const meaning = () => screen.getByTestId("org-automations-meaning");

describe("the organisation's Automations card", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(api.updateOrg).mockResolvedValue({ slug: "northwind", name: "Northwind" } as never);
  });

  it("is off when the organisation never chose or stored what this build cannot read, and says what each means", () => {
    for (const stored of [undefined, "ON"]) {
      wrap(stored);
      expect(select().value).toBe("off");
      expect(meaning()).toHaveTextContent("A make reads the discussion's files only, as before");
      cleanup();
    }
    wrap(undefined);
    expect([...select().options].map((o) => [o.value, o.textContent])).toEqual([
      ["off", "No"],
      ["on", "Yes"],
    ]);
    fireEvent.change(select(), { target: { value: "on" } });
    expect(meaning()).toHaveTextContent("members run it by hand or on a schedule");
  });

  it("saves `on` and says it is saved", async () => {
    wrap("off");
    expect(screen.getByRole("button", { name: "Save" })).toBeDisabled();
    fireEvent.change(select(), { target: { value: "on" } });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(api.updateOrg).toHaveBeenCalledWith("northwind", { automations: "on" }));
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
