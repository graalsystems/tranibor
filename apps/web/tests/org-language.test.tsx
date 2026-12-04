import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { OrgLanguageCard } from "@/components/admin/org-language";
import { api } from "@/lib/api";

/**
 * The organisation's console language on /admin (ADR 0241): English, French or each person's browser (the
 * default), saved by its administrator with `PATCH /orgs/{org}` (`language`); read-only otherwise.
 */
const session = vi.hoisted(() => ({ orgs: [] as { slug: string; name: string; language?: "en" | "fr" | null }[] }));
vi.mock("@/lib/session", () => ({ useSession: () => ({ org: "northwind", orgs: session.orgs }) }));
vi.mock("@/lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/api")>();
  return { ...real, api: { ...real.api, updateOrg: vi.fn() } };
});

function wrap(language: "en" | "fr" | null | undefined, canEdit = true) {
  session.orgs = [{ slug: "northwind", name: "Northwind", language }];
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <OrgLanguageCard org="northwind" canEdit={canEdit} />
    </QueryClientProvider>,
  );
}

const select = () => screen.getByLabelText("Language") as HTMLSelectElement;
const SAVE = "Save the console language";

describe("the organisation's console language card", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(api.updateOrg).mockResolvedValue({ slug: "northwind", name: "Northwind" } as never);
  });

  it("follows each person's browser when the organisation never chose, with nothing to save", () => {
    wrap(undefined);
    expect(select().value).toBe("");
    expect([...select().options].map((o) => o.value)).toEqual(["", "en", "fr"]);
    expect((screen.getByRole("button", { name: SAVE }) as HTMLButtonElement).disabled).toBe(true);
  });

  it("saves French, and back to each person's browser as null", async () => {
    wrap(null);
    fireEvent.change(select(), { target: { value: "fr" } });
    fireEvent.click(screen.getByRole("button", { name: SAVE }));
    await waitFor(() => expect(api.updateOrg).toHaveBeenCalledWith("northwind", { language: "fr" }));
    expect(await screen.findByText(/Saved: members who chose no language/)).toBeTruthy();
    document.body.innerHTML = "";
    wrap("fr");
    fireEvent.change(select(), { target: { value: "" } });
    fireEvent.click(screen.getByRole("button", { name: SAVE }));
    await waitFor(() => expect(api.updateOrg).toHaveBeenLastCalledWith("northwind", { language: null }));
  });

  it("is read-only for someone who does not administer the organisation", () => {
    wrap("fr", false);
    expect(select().disabled).toBe(true);
    expect(select().value).toBe("fr");
    expect(screen.queryByRole("button", { name: SAVE })).toBeNull();
  });
});
