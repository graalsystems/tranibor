import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { SectionRendue } from "@/components/admin/section";
import { sectionAcmeLayered } from "@/mocks/data";
import type { AdminSection } from "@/lib/types";

vi.mock("@/lib/api", async (importOriginal) => {
  const original = await importOriginal<typeof import("@/lib/api")>();
  return {
    ...original,
    api: { ...original.api, sectionCall: vi.fn(async () => ({ accent: "teal", product_name: "Acme" })) },
  };
});

function mount(section: AdminSection) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={client}>
      <SectionRendue section={section} org="acme" />
    </QueryClientProvider>,
  );
}

describe("a section whose blocks carry their own permission (S42-02)", () => {
  it("renders the title and the description of each block", async () => {
    mount(sectionAcmeLayered as AdminSection);
    expect(await screen.findByText("This organisation")).toBeInTheDocument();
    expect(screen.getByText("Applies to Acme only.")).toBeInTheDocument();
    expect(screen.getByText("The whole instance")).toBeInTheDocument();
    expect(screen.getByText(/needs platform administration/)).toBeInTheDocument();
  });

  it("renders fine once the API has filtered the platform block out", async () => {
    const filtree = { ...sectionAcmeLayered, blocks: [sectionAcmeLayered.blocks[0]] } as AdminSection;
    mount(filtree);
    expect(await screen.findByText("This organisation")).toBeInTheDocument();
    expect(screen.queryByText("The whole instance")).not.toBeInTheDocument();
    expect(within(screen.getByTestId("admin-section-acme-layered")).getAllByRole("button", { name: "Save" })).toHaveLength(1);
  });

  it("shows the description of an action block", () => {
    mount({
      id: "x",
      title: "x",
      scope: "organisation",
      permission: "member:manage",
      blocks: [{ kind: "action", label: "Rotate", description: "Rotates the key.", path: "/orgs/{org}/k" }],
    } as AdminSection);
    expect(screen.getByText("Rotates the key.")).toBeInTheDocument();
  });
});

describe("a form block's facts and exclusions on a section's page (#2955, #2956)", () => {
  const form = (title: string, extra: Record<string, unknown>) => ({
    kind: "form",
    title,
    read: `/orgs/{org}/${title}`,
    write: `/orgs/{org}/${title}`,
    schema: { type: "object", required: ["issuer"], properties: { issuer: { type: "string", title: "Issuer" } } },
    ...extra,
  });
  const section = {
    id: "x",
    title: "x",
    scope: "organisation",
    permission: "member:manage",
    blocks: [
      form("saml", { excludes: ["oidc"], facts: [{ key: "acs_url", label: "ACS URL", format: "url" }] }),
      form("oidc", { excludes: ["saml"] }),
    ],
  } as AdminSection;

  it("draws the facts under the title and warns on the form the configured one excludes", async () => {
    const { api } = await import("@/lib/api");
    vi.mocked(api.sectionCall).mockImplementation((async (_method: string, path: string) =>
      path.endsWith("/saml")
        ? { issuer: "https://idp.example.test", acs_url: "https://tranibor.example.test/acs" }
        : { issuer: "" }) as never);
    mount(section);
    expect(await screen.findByText("https://tranibor.example.test/acs")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Copy ACS URL" })).toBeInTheDocument();
    await waitFor(() => expect(screen.getAllByText(/one provider only/)).toHaveLength(1));
    expect(screen.getByText(/saml is set up.*before setting up oidc/)).toBeInTheDocument();
  });
});
