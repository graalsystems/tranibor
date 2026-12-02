// SPDX-License-Identifier: Apache-2.0
// The French rendering of the shared components whose file names start with a to l (ADR 0241). The expected
// texts are read from the French catalogue, so that no French is written here (ADR 0098), and each is checked
// to differ from English.
import { fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { Access } from "@/components/access";
import { ConfirmedGesture } from "@/components/confirmed-gesture";
import { DiffView } from "@/components/diff-view";
import { Glossary } from "@/components/glossary";
import { KnowledgeIndex } from "@/components/knowledge-index";
import { LOCALE_KEY, translate } from "@/lib/i18n";
import { en } from "@/lib/i18n/en";
import type { KnowledgeBase } from "@/lib/types";

vi.mock("@/lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/api")>();
  return {
    ...real,
    api: {
      ...real.api,
      searchKnowledgeBase: vi.fn(),
      putKnowledgeEvalSet: vi.fn(),
      runKnowledgeEval: vi.fn(),
      reindexKnowledgeBase: vi.fn(),
    },
  };
});

type Key = keyof typeof en;
const french = (key: Key, values?: Record<string, string | number>) =>
  translate("fr", key, values);
const english = (key: Key, values?: Record<string, string | number>) =>
  translate("en", key, values);
/** The French text, checked to be a translation rather than the English repeated. */
const translated = (key: Key, values?: Record<string, string | number>) => {
  expect(french(key, values)).not.toBe(english(key, values));
  return french(key, values);
};

const DIFF = `diff --git a/src/a.py b/src/a.py
--- a/src/a.py
+++ b/src/a.py
@@ -10,3 +10,3 @@ def f():
 keep
-old
+new
diff --git a/new.py b/new.py
--- /dev/null
+++ b/new.py
@@ -0,0 +1 @@
+x
`;

const base: KnowledgeBase = {
  slug: "framework",
  name: "Framework",
  scope: "org",
  serving_mode: "index",
  status: "active",
  index: { chunks: 12, documents: 5, mode: "full-text" },
  eval_set: [{ question: "Which TLS version?", expected: ["encryption.docx"] }],
  eval_result: {
    k: 5,
    recall: 0.8,
    mode: "full-text",
    ran_at: "2026-10-12T13:00:00",
    cases: [
      {
        question: "Which TLS version?",
        expected: ["encryption.docx"],
        found: [],
        returned: [],
      },
    ],
  },
};

beforeEach(() => window.localStorage.setItem(LOCALE_KEY, "fr"));
afterEach(() => window.localStorage.removeItem(LOCALE_KEY));

describe("the shared components a to l, in French (ADR 0241)", () => {
  it("says what an agent touched, refusals first, in French", () => {
    render(
      <Access
        acces={{
          events: 12,
          refusals: 1,
          access: [
            {
              nature: "network",
              target: "api.example.com",
              requests: 3,
              refusals: 1,
              reasons: [],
            },
          ],
        }}
      />,
    );
    expect(
      screen.getByText(translated("partsA.access.title")),
    ).toBeInTheDocument();
    expect(
      screen.getByText(translated("partsA.access.refused")),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("columnheader", {
        name: translated("partsA.access.target"),
      }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("columnheader", {
        name: translated("partsA.access.requests"),
      }),
    ).toBeInTheDocument();
    expect(
      screen.getByText(translated("partsA.access.kind.network")),
    ).toBeInTheDocument();
    expect(
      screen.getByText(
        translated("partsA.access.summary", { events: 12, refusals: 1 }),
        { exact: false },
      ),
    ).toBeInTheDocument();
    expect(
      screen.getByText(`— ${translated("partsA.access.noReason")}`, {
        exact: false,
      }),
    ).toBeInTheDocument();
  });

  it("reads a diff's counters and statuses in French", () => {
    render(<DiffView text={DIFF} isOutOfScope={(path) => path === "new.py"} />);
    expect(screen.getByTestId("diff-summary")).toHaveTextContent(
      translated("partsA.common.files.many", { count: 2 }),
    );
    const added = screen
      .getAllByTestId("diff-file")
      .find((file) => file.dataset.path === "new.py")!;
    expect(
      within(added).getByText(translated("partsA.diffView.status.added")),
    ).toBeInTheDocument();
    expect(within(added).getByTestId("diff-out-of-scope")).toHaveTextContent(
      translated("partsA.diffView.outOfScope"),
    );
  });

  it("explains the four notions and a request's path in French, the product's names kept", () => {
    render(<Glossary ici="agents" ouvert />);
    const glossary = screen.getByTestId("glossary");
    expect(
      within(glossary).getByText(translated("partsA.glossary.summary")),
    ).toBeInTheDocument();
    expect(
      within(glossary).getByRole("link", {
        name: translated("partsA.glossary.skill.term"),
      }),
    ).toHaveAttribute("href", "/skills");
    expect(
      within(glossary).getByText(
        translated("partsA.glossary.agent.definition"),
      ),
    ).toBeInTheDocument();
    const steps = within(
      screen.getByRole("list", { name: translated("partsA.glossary.flow") }),
    ).getAllByRole("listitem");
    expect(
      steps.filter((li) => li.textContent !== "→").map((li) => li.textContent),
    ).toEqual([
      translated("partsA.glossary.step1"),
      translated("partsA.glossary.step2"),
      translated("partsA.glossary.step3"),
      translated("partsA.glossary.step4"),
    ]);
  });

  it("asks for a confirmation with a French cancel and a French required mark", () => {
    render(
      <ConfirmedGesture
        question="abort?"
        confirmer="abort it"
        reason={{ label: "why", required: true }}
        action={vi.fn()}
      >
        abort
      </ConfirmedGesture>,
    );
    fireEvent.click(screen.getByRole("button", { name: "abort" }));
    expect(
      screen.getByRole("button", { name: translated("partsA.common.cancel") }),
    ).toBeInTheDocument();
    expect(
      screen.getByText(`why (${translated("partsA.confirmation.required")})`),
    ).toBeInTheDocument();
  });

  it("shows a knowledge base's index and eval set in French", () => {
    render(<KnowledgeIndex org="northwind" base={base} onChange={vi.fn()} />);
    expect(
      screen.getByText(translated("partsA.knowledgeIndex.evalSet")),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("button", {
        name: translated("partsA.knowledgeIndex.reindex"),
      }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("button", {
        name: translated("partsA.knowledgeIndex.search"),
      }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("button", {
        name: translated("partsA.knowledgeIndex.measure"),
      }),
    ).toBeInTheDocument();
    expect(
      screen.getByLabelText(translated("partsA.knowledgeIndex.searchLabel")),
    ).toBeInTheDocument();
    expect(screen.getByTestId("knowledge-recall")).toHaveTextContent(
      translated("partsA.knowledgeIndex.recall", { k: 5 }),
    );
    expect(
      screen.getByText(
        translated("partsA.knowledgeIndex.expected", {
          documents: "encryption.docx",
        }),
        { exact: false },
      ),
    ).toBeInTheDocument();
  });
});
