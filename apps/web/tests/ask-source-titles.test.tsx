// SPDX-License-Identifier: Apache-2.0
import { render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";
import { SourceList } from "@/components/ask/source-list";
import type { AgentSource } from "@/lib/assistants-api";
import { en } from "@/lib/i18n/en";
import { LOCALE_KEY, loadCatalogue } from "@/lib/i18n";

// The titles the server words itself for a list read (S63-94): `title_key` + `params`, said by the catalogue in
// the person's language; `title` (English) is only the fallback. A ticket's own title has no key.
const at = "2026-12-06T10:00:00Z";
const sources: AgentSource[] = [
  { n: 1, kind: "work_item", title: "What waits for you", title_key: "ask.source.whats_waiting", params: null, url: "/inbox", read_at: at },
  { n: 2, kind: "work_item", title: "Tickets waiting for a person", title_key: "ask.source.tickets_waiting", url: "", read_at: at },
  { n: 3, kind: "work_item", title: "Project Billing API", title_key: "ask.source.project", params: { project: "Billing API" }, url: "/projects/p1", read_at: at },
  { n: 4, kind: "work_item", title: "What changed since 2026-12-01", title_key: "ask.source.changes_since", params: { since: "2026-12-01" }, url: "", read_at: at },
  { n: 6, kind: "run", title: "Run triage (succeeded)", title_key: "ask.source.run", params: { stage: "triage", status: "succeeded" }, url: "/runs/r1", read_at: at },
  { n: 7, kind: "run", title: "Run (failed)", title_key: "ask.source.run_no_stage", params: { status: "failed" }, url: "", read_at: at },
  { n: 5, kind: "work_item", title: "REC-13 — Late supplier", url: "/work-items/w1", read_at: at },
];

async function inFrench(run: () => void) {
  await loadCatalogue("fr");
  window.localStorage.setItem(LOCALE_KEY, "fr");
  try {
    run();
  } finally {
    window.localStorage.removeItem(LOCALE_KEY);
  }
}

afterEach(() => window.localStorage.removeItem(LOCALE_KEY));

describe("the source titles", () => {
  it("read in English from the key", () => {
    render(<SourceList sources={sources} />);
    for (const s of sources) expect(screen.getByText(s.title)).toBeInTheDocument();
  });

  it("read in French when the person's language is French, never the English title the server wrote", async () => {
    await inFrench(() => {
      const { container } = render(<SourceList sources={sources} />);
      expect(screen.getByText("Ce qui vous attend")).toBeInTheDocument(); // lang: fr-ok
      expect(screen.getByText("Tickets qui attendent une personne")).toBeInTheDocument(); // lang: fr-ok
      expect(screen.getByText("Projet Billing API")).toBeInTheDocument(); // lang: fr-ok
      expect(screen.getByText("Ce qui a changé depuis le 2026-12-01")).toBeInTheDocument(); // lang: fr-ok
      // A run: its status is said in words, not left as the code (S63-113).
      expect(screen.getByText("Exécution triage (réussie)")).toBeInTheDocument(); // lang: fr-ok
      expect(screen.getByText("Exécution (échouée)")).toBeInTheDocument(); // lang: fr-ok
      expect(screen.getByText("REC-13 — Late supplier")).toBeInTheDocument(); // a ticket's own name is kept
      const cards = [...container.querySelectorAll("[data-testid=source-card]")].map((c) => c.getAttribute("data-title"));
      expect(cards).toContain("Projet Billing API"); // lang: fr-ok
      const keyed = sources.filter((s) => s.title_key);
      for (const s of keyed) {
        expect(screen.queryByText(s.title)).not.toBeInTheDocument();
        expect(cards).not.toContain(s.title);
      }
      // No English word of a keyed title is left on the chips.
      const english = new Set(keyed.flatMap((s) => en[s.title_key as keyof typeof en].replace(/\{\w+\}/g, "").split(/\s+/)).filter((w) => w.length > 3 && w !== "Tickets"));
      for (const word of english) expect(container.textContent ?? "").not.toMatch(new RegExp(`\\b${word}\\b`));
    });
  });

  it("fall back to the English title for a source journaled before the keys, and for a key this console does not know", async () => {
    const old: AgentSource = { n: 1, kind: "work_item", title: "What waits for you", url: "/inbox", read_at: at };
    const unknown: AgentSource = { n: 2, kind: "work_item", title: "Frobnicated lists", title_key: "ask.source.frobnicated", url: "", read_at: at };
    await inFrench(() => {
      render(<SourceList sources={[old, unknown]} />);
      expect(screen.getByText("What waits for you")).toBeInTheDocument();
      expect(screen.getByText("Frobnicated lists")).toBeInTheDocument();
    });
  });
});
