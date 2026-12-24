import { describe, expect, it } from "vitest";
import {
  adminGroups,
  adminTrail,
  sectionOf,
} from "@/components/shell/navigation";
import type { AdminSection } from "@/lib/types";

/** The pages below an extension's section (ADR 0265) are the section's: their title and their trail. */
const section = {
  id: "acme-feeds",
  title: "Feeds",
  scope: "organisation",
  permission: "tools:grant",
  blocks: [],
} as unknown as AdminSection;

const at = (below: string) => {
  const path = `/admin/x/acme-feeds${below}`;
  const found = sectionOf(path, adminGroups([section]));
  return { found: found?.label, trail: adminTrail(path, found) };
};

describe("the pages below an extension's section", () => {
  it("names the section on the creation page", () => {
    const { found, trail } = at("/0/new");
    expect(found).toBe("Feeds");
    expect(trail).toEqual([
      { href: "/admin/x/acme-feeds", label: "Feeds" },
      { label: "Create" },
    ]);
  });

  it("and on a row's page, which its key ends", () => {
    const { trail } = at("/0/rows/feed%201");
    expect(trail).toHaveLength(2);
    expect(trail[1]).toMatchObject({
      label: { props: { children: "feed 1" } },
    });
  });

  it("stays as it was on the section itself", () => {
    expect(at("").trail).toEqual([{ label: "Feeds" }]);
  });
});
