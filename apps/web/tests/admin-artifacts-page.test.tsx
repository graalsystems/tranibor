// SPDX-License-Identifier: Apache-2.0
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import ArtifactsSettingsPage from "@/app/admin/artifacts/page";
import AdminPage from "@/app/admin/page";
import SectionPage from "@/app/admin/x/[section]/page";
import { adminGroups } from "@/components/shell/navigation";
import { inTheReadersLanguage } from "@/lib/admin-sections";
import { api } from "@/lib/api";
import type { AdminSection } from "@/lib/types";

/** One page for what an organisation decides about artifacts, an extension's settings included (S95-18, ADR 0032). */
const replace = vi.hoisted(() => vi.fn());
vi.mock("next/navigation", () => ({ useRouter: () => ({ replace, push: vi.fn() }), usePathname: () => "/admin/artifacts" }));
vi.mock("@/lib/session", () => ({
  useSession: () => ({
    org: "northwind",
    orgs: [{ slug: "northwind", name: "Northwind" }],
    me: { memberships: [{ org: "northwind", role: "org_admin" }] },
  }),
}));
vi.mock("@/lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/api")>();
  return { ...real, api: { ...real.api, adminSections: vi.fn(), edition: vi.fn(), sectionCall: vi.fn() } };
});

const RETENTION = {
  id: "kept",
  title: "Kept artifacts",
  scope: "organisation",
  permission: "tools:grant",
  page: "artifacts",
  texts: {
    fr: {
      "How long they are kept": "Durée de conservation", // lang: fr-ok
      "Erase after": "Effacer après", // lang: fr-ok
      "One year": "Un an", // lang: fr-ok
      title: "never looked up: this is a key",
    },
  },
  blocks: [
    {
      kind: "form",
      title: "How long they are kept",
      excludes: ["How long they are kept", "Other"],
      read: "/orgs/{org}/kept",
      write: "/orgs/{org}/kept",
      schema: {
        type: "object",
        required: ["title"],
        properties: {
          title: {
            type: "string",
            title: "Erase after",
            description: "Counted from the last write",
            default: "One year",
            oneOf: [{ const: "One year", title: "One year" }, { const: "never", title: "Never" }],
          },
        },
      },
    },
  ],
} as unknown as AdminSection;
const ELSEWHERE = { ...RETENTION, id: "limits", title: "Limits", page: undefined, texts: undefined } as AdminSection;

function wrap(ui: React.ReactNode) {
  return render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>{ui}</QueryClientProvider>,
  );
}

beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(api.adminSections).mockResolvedValue([RETENTION, ELSEWHERE]);
  vi.mocked(api.edition).mockResolvedValue({ pages: { available: true } } as never);
  vi.mocked(api.sectionCall).mockResolvedValue({ title: "One year" });
});
afterEach(() => vi.unstubAllGlobals());

describe("the Artifacts page of the administration", () => {
  it("holds the core's three settings, then the section that completes the page, and no other", async () => {
    wrap(<ArtifactsSettingsPage />);
    expect(await screen.findByRole("heading", { name: "How long they are kept" })).toBeInTheDocument();
    expect(screen.getAllByRole("heading").map((h) => h.textContent)).toEqual([
      "Web pages and diagrams",
      "Records of pages",
      "Sharing",
      "How long they are kept",
    ]);
  });

  it("is the one entry of the navigation for them, and the section's old address leads there", async () => {
    const entries = adminGroups([RETENTION, ELSEWHERE]).flatMap((g) => g.entries.map((e) => e.href));
    expect(entries).toContain("/admin/artifacts");
    expect(entries).toContain("/admin/x/limits");
    expect(entries).not.toContain("/admin/x/kept");
    const params = Promise.resolve({ section: "kept" });
    wrap(<SectionPage params={Object.assign(params, { status: "fulfilled", value: { section: "kept" } })} />);
    await waitFor(() => expect(replace).toHaveBeenCalledWith("/admin/artifacts"));
  });

  it("leaves the overview without them", () => {
    const source = AdminPage.toString();
    expect(source).not.toMatch(/OrgArtifacts/);
  });
});

describe("a section's texts in the reader's language", () => {
  it("translates what a person reads and nothing a route reads", () => {
    const french = inTheReadersLanguage(RETENTION, "fr");
    const [form] = french.blocks as unknown as [{ title: string; read: string; excludes: string[]; schema: { required: string[]; properties: Record<string, Record<string, unknown>> } }];
    expect(form.title).toBe("Durée de conservation"); // lang: fr-ok
    expect(form.excludes).toEqual(["Durée de conservation", "Other"]); // lang: fr-ok
    expect(form.read).toBe("/orgs/{org}/kept");
    const field = form.schema.properties.title!;
    expect(form.schema.required).toEqual(["title"]);
    expect(field.title).toBe("Effacer après"); // lang: fr-ok
    expect(field.description).toBe("Counted from the last write");
    expect(field.default).toBe("One year");
    expect(field.oneOf).toEqual([{ const: "One year", title: "Un an" }, { const: "never", title: "Never" }]); // lang: fr-ok
    expect(french.texts).toBeUndefined();
  });

  it("is left as written in English, and when the section carries no texts", () => {
    expect(inTheReadersLanguage(RETENTION, "en")).toBe(RETENTION);
    expect(inTheReadersLanguage(ELSEWHERE, "fr")).toBe(ELSEWHERE);
  });

  it("draws no empty choice for a required one that is made", async () => {
    wrap(<ArtifactsSettingsPage />);
    const select = (await screen.findByLabelText(/Erase after/)) as HTMLSelectElement;
    await waitFor(() => expect([...select.options].map((o) => o.textContent)).toEqual(["One year", "Never"]));
  });
});
