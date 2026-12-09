import { describe, expect, it } from "vitest";
import {
  filterOf,
  inFilter,
  installOffer,
  newestOffered,
  PLUGIN_FILTERS,
  pluginHref,
  pluginRows,
  pluginsListHref,
  statusRank,
} from "@/lib/plugins";
import type {
  InstalledPlugin,
  PluginApproval,
  PluginSource,
} from "@/lib/types";

/** The rows of Library → Plugins (OR-1209-plugins): one per name found installed, offered or waiting. */
const EMPTY = {
  agents: [],
  skills: [],
  templates: [],
  evals: [],
  procedures: [],
  servers: [],
};

function installed(
  name: string,
  extra: Partial<InstalledPlugin> = {},
): InstalledPlugin {
  return {
    name,
    version: "1.0.0",
    source: "northwind",
    digest: "sha256:ab",
    publisher: "P",
    license: "Apache-2.0",
    description: `the ${name} plugin`,
    default: false,
    contents: EMPTY,
    installed_by: null,
    installed_at: "2026-10-25T10:00:00Z",
    latest: null,
    ...extra,
  };
}

const version = (v: string, admissible = true) => ({
  version: v,
  core: ">=0.20.0",
  admissible,
});
const source = (
  name: string,
  plugins: PluginSource["plugins"],
): PluginSource => ({
  name,
  index: `oci://${name}`,
  trust: { mode: "none" },
  plugins,
  error: null,
  approval: { single: [] },
});
const approval = (
  name: string,
  status: "pending" | "approved",
): PluginApproval => ({
  id: `pa-${name}-${status}`,
  action: "install",
  source: "northwind",
  name,
  version: "1.0.0",
  digest: "sha256:ab",
  reason: "r",
  default: false,
  requested_by: "a@acme.dev",
  status,
  decided_by: null,
  created_at: "2026-10-28T09:00:00Z",
  decided_at: null,
});

const SOURCES = [
  source("northwind", [
    { name: "notes", description: "take notes", versions: [version("0.3.0")] },
    { name: "triage", description: null, versions: [version("1.2.0")] },
    { name: "old", description: null, versions: [version("2.0.0", false)] },
  ]),
  source("partner", [
    { name: "notes", description: null, versions: [version("0.2.0")] },
  ]),
];

const rows = () =>
  pluginRows(
    [installed("triage", { latest: "1.2.0" }), installed("servicenow")],
    SOURCES,
    [approval("hello", "pending"), approval("notes", "approved")],
  );
const byName = (name: string) => {
  const row = rows().find((r) => r.name === name);
  if (!row) throw new Error(`no row ${name}`);
  return row;
};

describe("pluginRows", () => {
  it("keeps installed-only, offered-only and approval-only names, sorted", () => {
    expect(rows().map((r) => r.name)).toEqual([
      "hello",
      "notes",
      "old",
      "servicenow",
      "triage",
    ]);
    expect(byName("servicenow").offers).toEqual([]);
    expect(byName("hello").offers).toEqual([]);
    expect(byName("hello").pending).toHaveLength(1);
    expect(byName("notes").decided).toHaveLength(1);
    expect(byName("notes").pending).toHaveLength(0);
    expect(byName("notes").offers.map((o) => o.source)).toEqual([
      "northwind",
      "partner",
    ]);
  });

  it("describes a plugin by its installed description, else by the first offer's", () => {
    expect(byName("triage").description).toBe("the triage plugin");
    expect(byName("notes").description).toBe("take notes");
    expect(byName("hello").description).toBeNull();
  });

  it("copes with sources not read yet", () => {
    expect(
      pluginRows([installed("a")], undefined, []).map((r) => r.name),
    ).toEqual(["a"]);
  });
});

describe("filters, rank and offers", () => {
  it("puts each row in the filters it belongs to", () => {
    const count = (f: (typeof PLUGIN_FILTERS)[number]) =>
      rows()
        .filter((r) => inFilter(r, f))
        .map((r) => r.name);
    expect(count("all")).toHaveLength(5);
    expect(count("installed")).toEqual(["servicenow", "triage"]);
    expect(count("updates")).toEqual(["triage"]);
    expect(count("waiting")).toEqual(["hello"]);
    expect(count("available")).toEqual(["notes"]);
  });

  it("reads the status filter of an address, `all` by default", () => {
    expect(filterOf("updates")).toBe("updates");
    expect(filterOf("nonsense")).toBe("all");
    expect(filterOf(null)).toBe("all");
  });

  it("ranks what needs a person first", () => {
    const ranks = Object.fromEntries(
      rows().map((r) => [r.name, statusRank(r)]),
    );
    expect(ranks).toEqual({
      hello: 0,
      triage: 1,
      servicenow: 2,
      notes: 3,
      old: 4,
    });
  });

  it("installs from the one source that offers an admissible version, at its newest", () => {
    expect(installOffer(byName("old"))).toBeNull(); // nothing admissible
    expect(installOffer(byName("triage"))).toBeNull(); // installed
    expect(installOffer(byName("hello"))).toBeNull(); // waits
    expect(installOffer(byName("notes"))).toBeNull(); // two sources: choose on its page
    const single = pluginRows([], [SOURCES[0]!], []).find(
      (r) => r.name === "notes",
    )!;
    expect(installOffer(single)).toEqual({
      source: "northwind",
      version: "0.3.0",
    });
  });

  it("says the newest offered version of each source", () => {
    expect(newestOffered(byName("triage"))).toBe("1.2.0");
    expect(newestOffered(byName("notes"))).toBe(
      "0.3.0 (northwind), 0.2.0 (partner)",
    );
    expect(newestOffered(byName("old"))).toBe("");
    expect(newestOffered(byName("servicenow"))).toBe("");
  });
});

describe("addresses", () => {
  it("opens a plugin on its own path, except a name the library's static segments hold", () => {
    expect(pluginHref("servicenow")).toBe("/library/plugins/servicenow");
    expect(pluginHref("installed")).toBe(
      "/library/plugins/installed?name=installed",
    );
    expect(pluginHref("profile")).toBe(
      "/library/plugins/installed?name=profile",
    );
  });

  it("keeps the list's filters in its address", () => {
    expect(pluginsListHref({})).toBe("/library/plugins");
    expect(pluginsListHref({ status: "all" })).toBe("/library/plugins");
    expect(pluginsListHref({ status: "updates", source: "northwind" })).toBe(
      "/library/plugins?status=updates&source=northwind",
    );
    expect(pluginsListHref({ source: "a b" })).toBe(
      "/library/plugins?source=a+b",
    );
  });
});
