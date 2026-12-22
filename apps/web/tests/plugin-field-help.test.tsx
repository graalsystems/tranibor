import { render, screen, within } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { ConfigurationNeeded, configurationGaps } from "@/components/connectors/configuration-needed";
import { whereToFind } from "@/components/info-tip";
import { SchemaForm, type JsonSchema } from "@/components/schema-form";
import { EMPTY_DRAFT, SecretField } from "@/components/secret-field";
import type { OrgConnector } from "@/lib/types";

/**
 * A plugin's help for a field reads the same wherever the field is drawn (S91-34): the description behind an (i)
 * next to the field's name, its `https:` addresses as links there, and the page where the value is found as a
 * visible "Where to find it" link: a settings field (`config_schema`), a sealed secret (`secret_fields`), a gap of a
 * connector that cannot start, and a member's own secret (tests/info-tip.test.tsx).
 */
const GODADDY = "https://developer.godaddy.com/keys";
const TOKEN_HELP = `A personal access token of GoDaddy's developer dashboard, with the scopes domains.domain:read and domains.dns:update. ${GODADDY}`;

const SCHEMA: JsonSchema = {
  type: "object",
  required: ["base_url", "token"],
  properties: {
    base_url: { type: "string", description: "The Grafana URL, e.g. https://grafana.example.com" },
    api: { type: "string", description: "BoondManager's REST API, e.g. https://ui.boondmanager.com/api." },
    endpoint: { type: "string", description: "https://www.linkedin.com/oauth/v2/authorization" },
    token: { type: "string", description: TOKEN_HELP },
  },
};

/** The links beside a field, not the ones inside its folded help. */
const beside = (row: HTMLElement) =>
  within(row)
    .getAllByRole("link")
    .filter((a) => a.closest("[data-testid='info-tip-bubble']") === null);

const folded = (element: Element) =>
  /(^| )hidden( |$)/.test(element.closest("[data-testid='info-tip-bubble']")?.className ?? "");

function expectWhereToFind(scope: HTMLElement) {
  const where = within(scope).getByRole("link", { name: "Where to find it" });
  expect(where).toHaveAttribute("href", GODADDY);
  expect(where).toHaveAttribute("target", "_blank");
  expect(where).toHaveAttribute("rel", "noopener noreferrer");
}

describe("where a plugin's help says the value is found", () => {
  it("is the https address that ends the help, never an example, an endpoint or an unsafe address", () => {
    expect(whereToFind(TOKEN_HELP)).toBe(GODADDY);
    expect(whereToFind(`See ${GODADDY}.`)).toBe(GODADDY);
    expect(whereToFind(`Created at ${GODADDY}, then pasted here.`)).toBeUndefined();
    expect(whereToFind("The Grafana URL, e.g. https://grafana.example.com")).toBeUndefined();
    expect(whereToFind("The instance, for example https://dev12345.service-now.com")).toBeUndefined();
    expect(whereToFind("https://www.linkedin.com/oauth/v2/authorization")).toBeUndefined();
    expect(whereToFind("Open http://keys.vendor.example.org/me")).toBeUndefined();
    expect(whereToFind("Open javascript:alert(1)")).toBeUndefined();
    expect(whereToFind("Your key: https://intranet.test/keys")).toBeUndefined();
  });
});

describe("a settings field of a plugin (config_schema)", () => {
  it("puts the description behind an (i) next to the name, and links where the value is found", () => {
    render(<SchemaForm schema={SCHEMA} value={{}} onChange={() => {}} />);
    const about = screen.getByRole("button", { name: "About token" });
    expect(about).toHaveAccessibleDescription(TOKEN_HELP);
    expect(folded(screen.getByText(/^A personal access token of GoDaddy/))).toBe(true);
    // The control is still described by the help, and by the link.
    const control = screen.getByLabelText(/^token/);
    const described = (control.getAttribute("aria-describedby") ?? "").split(" ");
    expect(described).toContain(about.getAttribute("aria-describedby"));
    expectWhereToFind(about.parentElement!.parentElement!);
    // One "Where to find it" only: an example, an API's address and an OAuth endpoint are not where a value is found.
    expect(screen.getAllByRole("link", { name: "Where to find it" })).toHaveLength(1);
    expect(screen.queryByRole("link", { name: /grafana\.example\.com/ })).toBeNull();
  });
});

describe("a field with its own documentation link (x-link)", () => {
  it("offers where the value is found first, then the documentation when it is another page", () => {
    const schema: JsonSchema = {
      type: "object",
      properties: {
        token: { type: "string", description: TOKEN_HELP, "x-link": "https://developer.godaddy.com/docs/api-users/auth/how-to" },
        same: { type: "string", description: `Its page. ${GODADDY}`, "x-link": GODADDY },
      },
    };
    render(<SchemaForm schema={schema} value={{}} onChange={() => {}} />);
    const row = screen.getByRole("button", { name: "About token" }).parentElement!.parentElement!;
    expect(beside(row).map((a) => [a.textContent, a.getAttribute("href")])).toEqual([
      ["Where to find it", GODADDY],
      ["Documentation", "https://developer.godaddy.com/docs/api-users/auth/how-to"],
    ]);
    const same = screen.getByRole("button", { name: "About same" }).parentElement!.parentElement!;
    expect(beside(same).map((a) => a.textContent)).toEqual(["Where to find it"]);
  });
});

describe("a sealed secret of a plugin (secret_fields)", () => {
  it("puts the description behind an (i) next to the name, and links where the value is found", () => {
    render(
      <SecretField
        field="token"
        hint={SCHEMA.properties!.token}
        draft={EMPTY_DRAFT}
        onChange={() => {}}
      />,
    );
    const row = screen.getByTestId("secret-token");
    expect(within(row).getByRole("button", { name: "About token" })).toHaveAccessibleDescription(TOKEN_HELP);
    expect(folded(within(row).getByText(/^A personal access token of GoDaddy/))).toBe(true);
    expectWhereToFind(row);
  });

  it("does the same on a connector's existing secret", () => {
    render(<SecretField field="token" hint={SCHEMA.properties!.token} onSave={vi.fn()} onClear={vi.fn()} />);
    const row = screen.getByTestId("secret-token");
    expect(within(row).getByRole("button", { name: "About token" })).toHaveAccessibleDescription(TOKEN_HELP);
    expectWhereToFind(row);
  });
});

describe("what a plugin connector lacks before it starts", () => {
  it("names each missing field with its help behind an (i) and where to find it", () => {
    const instance = {
      name: "dns-godaddy",
      config: {},
      secrets: [],
      server: { plugin: "dns-godaddy", version: "0.1.0", server: "dns-godaddy", config_schema: SCHEMA, secret_fields: ["token"] },
    } as unknown as OrgConnector;
    const gaps = configurationGaps(instance);
    render(<ConfigurationNeeded instance={instance} gaps={gaps} onConfigure={() => {}} />);
    const gap = screen.getByTestId("gap-token");
    expect(within(gap).getByRole("button", { name: "About token" })).toHaveAccessibleDescription(TOKEN_HELP);
    expectWhereToFind(gap);
    expect(within(screen.getByTestId("gap-base_url")).queryByRole("link")).toBeNull();
  });
});
