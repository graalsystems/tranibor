import { describe, expect, it } from "vitest";
import {
  excludingBlocks,
  formStatus,
  groupInstanceRows,
  instanceStatus,
  instanceValueKind,
  keptBlocks,
  pairedSecret,
  pathSpans,
  shownFacts,
} from "@/lib/identity";
import type { AdminForm, AdminSection } from "@/lib/types";

const row = (key: string, value: string, label = key) => ({ key, label, value, source: "settings" });

describe("the Identity page's pure helpers (OR-1209-identity)", () => {
  it("groups the sign-in rows by prefix, in a fixed order, keeping the API's order inside a group", () => {
    const groups = groupInstanceRows([
      row("session.max_age", "8 h"),
      row("oidc.issuer", "https://x"),
      row("mcp.oauth.enabled", "enabled"),
      row("oidc.scopes", "openid"),
      row("dev_login.enabled", "disabled"),
      row("bootstrap.org", "none"),
      row("zzz", "?"),
    ]);
    expect(groups.map((g) => g.group)).toEqual(["oidc", "mcp", "session", "other"]);
    expect(groups[0]?.rows.map((r) => r.key)).toEqual(["oidc.issuer", "oidc.scopes"]);
    expect(groups[2]?.rows.map((r) => r.key)).toEqual(["session.max_age", "dev_login.enabled", "bootstrap.org"]);
  });

  it("leaves a group out when it has no row", () => {
    expect(groupInstanceRows([row("oidc.issuer", "x")]).map((g) => g.group)).toEqual(["oidc"]);
  });

  it("classifies a value", () => {
    expect(instanceValueKind(row("oidc.client_secret", "missing"))).toBe("missing");
    expect(instanceValueKind(row("oidc.client_secret", "set"))).toBe("set");
    expect(instanceValueKind(row("dev_login.enabled", "enabled"))).toBe("enabled");
    expect(instanceValueKind(row("dev_login.enabled", "disabled"))).toBe("disabled");
    expect(instanceValueKind(row("oidc.issuer", "not configured"))).toBe("unset");
    expect(instanceValueKind(row("bootstrap.org", "none"))).toBe("unset");
    expect(instanceValueKind(row("oidc.issuer", "https://sso.example.test"))).toBe("identifier");
    expect(instanceValueKind(row("oidc.client_id", "abc"))).toBe("identifier");
    expect(instanceValueKind(row("mcp.oauth.audience", "tranibor"))).toBe("identifier");
    expect(instanceValueKind(row("mcp.oauth.client.cli", "id, callback port 1"))).toBe("identifier");
    expect(instanceValueKind(row("session.max_age", "8 h"))).toBe("text");
  });

  it("summarises the instance's sign-in; a null issuer host is the development issuer", () => {
    expect(
      instanceStatus([
        row("oidc.issuer", "https://sso.example.test/realms/x"),
        row("oidc.client_secret", "set"),
        row("dev_login.enabled", "enabled"),
        row("mcp.oauth.enabled", "disabled"),
      ]),
    ).toEqual({ issuerHost: "sso.example.test", secret: "set", devLogin: true, mcpOAuth: false });
    expect(
      instanceStatus([row("oidc.issuer", "not configured"), row("oidc.client_secret", "not configured")]),
    ).toEqual({ issuerHost: null, secret: null, devLogin: false, mcpOAuth: false });
  });

  it("says whether a form is configured: by its required fields, else by any value", () => {
    const withRequired = { properties: { a: {}, b: {} }, required: ["a"] };
    expect(formStatus(withRequired, { a: "x" })).toBe("configured");
    expect(formStatus(withRequired, { b: "x" })).toBe("not_set_up");
    expect(formStatus(withRequired, { a: [] })).toBe("not_set_up");
    const open = { properties: { a: {}, b: {} } };
    expect(formStatus(open, { a: 3 })).toBe("configured");
    expect(formStatus(open, { a: "", b: {} })).toBe("not_set_up");
    expect(formStatus(open, undefined)).toBeNull();
  });

  it("pairs a table with the secret_once block that mints its rows, by path", () => {
    const blocks = [
      { kind: "table", title: "t", list: "/orgs/{org}/scim/tokens", columns: [] },
      { kind: "secret_once", label: "mint", path: "/orgs/{org}/scim/tokens", secret_field: "token" },
      { kind: "secret_once", label: "other", path: "/elsewhere", secret_field: "token" },
    ] as AdminSection["blocks"];
    expect([...pairedSecret(blocks)]).toEqual([[0, 1]]);
  });

  it("splits prose around paths and strips the trailing punctuation", () => {
    expect(pathSpans("Metadata at /api/v1/saml/<slug>/metadata, then /login?org=<slug>. Use and/or.")).toEqual([
      { kind: "text", text: "Metadata at " },
      { kind: "path", text: "/api/v1/saml/<slug>/metadata" },
      { kind: "text", text: ", then " },
      { kind: "path", text: "/login?org=<slug>" },
      { kind: "text", text: ". Use and/or." },
    ]);
    expect(pathSpans("no path here")).toEqual([{ kind: "text", text: "no path here" }]);
  });

  it("keeps the original index of a block when one in front is dropped", () => {
    const section = {
      id: "s",
      title: "s",
      scope: "organisation",
      permission: "p",
      blocks: [
        { kind: "table", title: "core", list: "/platform/identity", columns: [] },
        { kind: "table", title: "tokens", list: "/orgs/{org}/scim", columns: [] },
      ],
    } as AdminSection;
    expect(keptBlocks(section).map((k) => k.index)).toEqual([1]);
  });
});

describe("a form block's facts and exclusions (#2955, #2956)", () => {
  it("shows the facts the read returned, in the declared order, and drops the empty ones", () => {
    const facts = [
      { key: "b", label: "B" },
      { key: "a", label: "A" },
      { key: "c", label: "C" },
      { key: "d", label: "D" },
      { key: "e", label: "E" },
    ];
    expect(shownFacts(facts, { a: "1", b: "2", c: "", d: null })).toEqual([facts[0], facts[1]]);
    expect(shownFacts(facts, undefined)).toEqual([]);
    expect(shownFacts(undefined, { a: "1" })).toEqual([]);
    // A falsy value that is not empty is a value.
    expect(shownFacts([{ key: "n", label: "N" }], { n: 0 })).toHaveLength(1);
  });

  it("names the forms a block excludes, never itself, and ignores a title that is not among the blocks", () => {
    const form = (title: string, excludes?: string[]) =>
      ({ kind: "form", title, schema: {}, read: `/${title}`, write: `/${title}`, excludes }) as AdminForm;
    const saml = form("SAML", ["OIDC", "SAML", "Gone"]);
    const oidc = form("OIDC", ["SAML"]);
    const table = { kind: "table", title: "OIDC", list: "/t", columns: [] } as unknown as AdminSection["blocks"][number];
    expect(excludingBlocks(saml, [saml, oidc, table])).toEqual([oidc]);
    expect(excludingBlocks(oidc, [oidc])).toEqual([]);
    expect(excludingBlocks(form("x"), [saml, oidc])).toEqual([]);
  });
});
