// SPDX-License-Identifier: Apache-2.0
import { render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";
import { StepList } from "@/components/ask/step-list";
import type { AgentStep } from "@/lib/assistants-api";
import { LOCALE_KEY, loadCatalogue } from "@/lib/i18n";

// Step labels the person reads in her language (S63-97): the server says `label_key` + `params`, the console
// translates; `label` (English) is only the fallback.
const waiting: AgentStep = {
  id: "s1",
  kind: "read",
  label: "Checked what is waiting for you",
  label_key: "ask.step.whats_waiting.done",
  params: {},
  state: "done",
};
const base: AgentStep = {
  id: "s2",
  kind: "knowledge",
  label: "Searched Coach policies",
  label_key: "ask.step.knowledge_search.done",
  params: { what: "Coach policies" },
  state: "done",
};
const generic: AgentStep = {
  id: "s3",
  kind: "knowledge",
  label: "Searched the documents",
  label_key: "ask.step.knowledge_search.done",
  params: { what: "the documents", what_key: "ask.step.what.documents" },
  state: "done",
};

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

describe("the step labels", () => {
  it("read in English from the key", () => {
    render(<StepList steps={[waiting, base, generic]} />);
    expect(screen.getByText("Checked what is waiting for you")).toBeInTheDocument();
    expect(screen.getByText("Searched Coach policies")).toBeInTheDocument();
    expect(screen.getByText("Searched the documents")).toBeInTheDocument();
  });

  it("name the search engine that answered, in each language, before the query", async () => {
    const searched: AgentStep = {
      id: "s4",
      kind: "web",
      label: "Searched the web with Staan: vat rates",
      label_key: "ask.step.web_search.done",
      params: { engine: "Staan", query: "vat rates" },
      state: "done",
    };
    const { unmount } = render(<StepList steps={[searched]} />);
    expect(screen.getByText("Searched the web with Staan: vat rates")).toBeInTheDocument();
    unmount();
    await inFrench(() => {
      render(<StepList steps={[searched]} />);
      expect(screen.getByText("Recherche sur le web avec Staan: vat rates")).toBeInTheDocument(); // lang: fr-ok
    });
  });

  it("read in French when the person's language is French, names kept and generic words translated", async () => {
    await inFrench(() => {
      render(<StepList steps={[waiting, base, generic]} />);
      expect(screen.getByText("Ce qui vous attend a été vérifié")).toBeInTheDocument(); // lang: fr-ok
      expect(screen.getByText("Recherche terminée : Coach policies")).toBeInTheDocument(); // lang: fr-ok
      expect(screen.getByText("Recherche terminée : les documents")).toBeInTheDocument(); // lang: fr-ok
      expect(screen.queryByText("Checked what is waiting for you")).not.toBeInTheDocument();
    });
  });

  it("append a web search's query after the translated label", async () => {
    const search: AgentStep = {
      id: "s4",
      kind: "web",
      label: "Searching the web: tax rates",
      label_key: "ask.step.web_search.doing",
      params: { query: "tax rates" },
      state: "started",
    };
    await inFrench(() => {
      render(<StepList steps={[search]} />);
      expect(screen.getByText("Recherche sur le web: tax rates")).toBeInTheDocument(); // lang: fr-ok
    });
  });

  it("fall back to the English label for an old journal row without a key, and for a key this console does not know", async () => {
    const old: AgentStep = { id: "s5", kind: "read", label: "Read REC-12", state: "done" };
    const unknown: AgentStep = { ...old, id: "s6", label: "Frobnicated REC-13", label_key: "ask.step.frobnicate.done" };
    await inFrench(() => {
      render(<StepList steps={[old, unknown]} />);
      expect(screen.getByText("Read REC-12")).toBeInTheDocument();
      expect(screen.getByText("Frobnicated REC-13")).toBeInTheDocument();
    });
  });
});
