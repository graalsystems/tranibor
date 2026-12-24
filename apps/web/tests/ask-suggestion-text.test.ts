// SPDX-License-Identifier: Apache-2.0
import { describe, expect, it } from "vitest";
import { suggestionText } from "@/components/ask/suggestions";
import { en } from "@/lib/i18n/en";
import { fr } from "@/lib/i18n/fr";

const read = (catalogue: typeof en | typeof fr) =>
  suggestionText((key, values) => catalogue[key].replace("{key}", String(values?.key)), { key: "item_moved", params: { key: "ACME-12", project: "Billing" } });

describe("the sentence of a moved work item (S63-167)", () => {
  it("names the item in both languages", () => {
    expect(read(en)).toBe("Where is ACME-12 at?");
    expect(read(fr)).toBe("Où en est ACME-12 ?"); // lang: fr-ok
  });
});
