// SPDX-License-Identifier: Apache-2.0
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { expect, test } from "vitest";
import type { Starter } from "@/lib/agent-templates";

const starters = JSON.parse(readFileSync(join(process.cwd(), "public/agent-starters.json"), "utf8")) as Starter[];
const TRADES = ["Finance", "HR", "Recruiting", "Sales", "Delivery management", "Back office", "Engineering"];

test("every trade has a starting point, and no two share an id or a name", () => {
  expect(new Set(starters.map((s) => s.trade))).toEqual(new Set(TRADES));
  expect(new Set(starters.map((s) => s.id)).size).toBe(starters.length);
  expect(new Set(starters.map((s) => s.display_name)).size).toBe(starters.length);
});

test("each one asks for its inputs, says its task and states its limits", () => {
  for (const starter of starters) {
    const text = starter.spec.instructions ?? "";
    expect(text, starter.id).toMatch(/Ask for these before you start.*\n(- .+\n)+\n.+\n\nLimits:\n(- .+\n?)+$/);
    expect(starter.display_name && starter.description, starter.id).toBeTruthy();
    // Only a starter of a trade that reads code gets the default workspace.
    expect(starter.spec.workspace, starter.id).toBe(starter.trade === "Engineering" ? undefined : "none");
  }
});
