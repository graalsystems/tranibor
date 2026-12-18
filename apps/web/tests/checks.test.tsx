import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { EvidencePanel } from "@/components/evidence";
import { checkRows, checksDetail, checksOf } from "@/lib/checks";
import { translate } from "@/lib/i18n";
import type { Translate } from "@/lib/next-step";

const en: Translate = (key, values) => translate("en", key, values);
const fr: Translate = (key, values) => translate("fr", key, values);

describe("what a step checked, under its box (ADR 0316, #3242)", () => {
  it("shows any trade's checks, the worst first, two at most", () => {
    const evidence = {
      checks: [
        { name: "tests", label: "Tests", outcome: "passed", passed: 37, total: 37 },
        { name: "gdpr", label: "GDPR clauses", outcome: "failed", passed: 11, total: 12 },
        { name: "cve", label: "Critical vulnerabilities", outcome: "warning", detail: "2 medium" },
      ],
      measured: ["checks.tests"],
    };
    expect(checksDetail(evidence, en)).toBe("✗ GDPR clauses 11/12  ⚠ Critical vulnerabilities  +1");
  });

  it("a runner's check speaks the reader's language; an agent's keeps its author's words", () => {
    const measured = {
      checks: [{ name: "typecheck", label: "Type check", outcome: "passed" }],
      measured: ["checks.typecheck"],
    };
    expect(checksDetail(measured, fr)).toBe("✓ Typage");
    const declared = { checks: [{ name: "typecheck", label: "Type check", outcome: "passed" }], measured: [] };
    expect(checksDetail(declared, fr)).toBe("✓ Type check");
  });

  it("says nothing of a step that lists no checks: the map falls back on #3259's test count", () => {
    expect(checksDetail({ facts: { tests_run: 39, diff_files: 3 } }, en)).toBeNull();
    expect(checksDetail({ facts: { tests_run: 39, diff_files: 3 }, checks: [] }, en)).toBeNull();
  });

  it("drops what is not a check rather than break the map", () => {
    expect(checksOf({ checks: [{ name: "x" }, null, { name: "y", label: "Y", outcome: "nope" }] })).toEqual([]);
    expect(checksOf({ checks: "tests" })).toEqual([]);
  });

  it("a panel lists each check with its count and detail, and drops the fact row it replaces", () => {
    const evidence = {
      facts: { tests_run: 37, tests_failed: 0, tests_passed: true, diff_files: 2 },
      checks: [
        { name: "tests", label: "Tests", outcome: "passed", passed: 37, total: 37 },
        { name: "rows", label: "Rows in range", outcome: "warning", passed: 997, total: 1000, detail: "3 negative amounts" },
      ],
      measured: ["checks.tests", "facts.tests_run"],
    };
    const { rows, shown } = checkRows(evidence, en);
    expect(rows).toEqual([
      ["Tests", "✓ 37/37", "checks.tests"],
      ["Rows in range", "⚠ 997/1000 — 3 negative amounts", "checks.rows"],
    ]);
    expect(shown.has("tests")).toBe(true);

    render(<EvidencePanel evidence={evidence as never} />);
    expect(screen.getByText(/Rows in range/)).toHaveTextContent("⚠ 997/1000 — 3 negative amounts");
    expect(screen.getAllByText(/Tests/)).toHaveLength(1);
  });
});
