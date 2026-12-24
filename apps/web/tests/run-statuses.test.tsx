// SPDX-License-Identifier: Apache-2.0
/**
 * A run's status reads in the reader's language on every page (OR-1224-run-statuses). The console printed the
 * API's code ("Running", "timed out") to a French reader, page by page; one table now says them all, and the
 * last test refuses a page that prints a code again.
 */
import { readdirSync, readFileSync } from "node:fs";
import { join, relative } from "node:path";
import { render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeAll, describe, expect, it } from "vitest";
import { RemoteTaskCard } from "@/components/remote/remote-task";
import { ProjectBadge, RunBadge } from "@/components/ui";
import { runOutcome } from "@/components/ticket/run-outcome";
import { loadCatalogue, LOCALE_KEY, translate } from "@/lib/i18n";
import type { Translate } from "@/lib/next-step";
import { remoteTask } from "@/lib/remote-run";
import { interpreterStatusWord, projectStatusWord, runStatusWord } from "@/lib/statuses";

const en: Translate = (key, values) => translate("en", key, values);
const fr: Translate = (key, values) => translate("fr", key, values);

beforeAll(() => loadCatalogue("fr"));
afterEach(() => localStorage.clear());

describe("a status in words", () => {
  it("keeps the English a reader had", () => {
    const codes = ["queued", "running", "succeeded", "failed", "cancelled", "timed_out"];
    expect(codes.map((code) => runStatusWord(code, en))).toEqual(codes.map((code) => code.replace("_", " ")));
  });

  it("says a run, a request and a project in French", () => {
    expect(["queued", "running", "succeeded", "failed", "cancelled", "timed_out"].map((c) => runStatusWord(c, fr))).toEqual([
      "en file", // lang: fr-ok
      "en cours", // lang: fr-ok
      "réussie", // lang: fr-ok
      "échouée", // lang: fr-ok
      "annulée", // lang: fr-ok
      "délai dépassé", // lang: fr-ok
    ]);
    expect(runStatusWord("scope_change", fr)).toBe("changement de périmètre"); // lang: fr-ok
    expect(projectStatusWord("archived", fr)).toBe("archivé"); // lang: fr-ok
    expect(interpreterStatusWord("TERMINATED", fr)).toBe("interrompu"); // lang: fr-ok
    expect(runOutcome({ status: "cancelled" }, fr).label).toBe("annulée"); // lang: fr-ok
  });

  it("reads a remote agent's state as A2A writes it", () => {
    expect(runStatusWord("input-required", en)).toBe("input required");
    expect(runStatusWord("input-required", fr)).toBe("réponse attendue"); // lang: fr-ok
  });

  it("says a code it does not know, rather than nothing", () => {
    expect(runStatusWord("half_done", fr)).toBe("half done");
    expect(runStatusWord("constructor", en)).toBe("constructor");
  });
});

describe("a remote agent's task", () => {
  it("says its states and how it ended in French", async () => {
    localStorage.setItem(LOCALE_KEY, "fr");
    const task = remoteTask([
      { seq: 1, type: "remote.started", ts: "2026-10-16T10:00:00Z", payload: { endpoint: "https://a.test/rpc" } },
      { seq: 2, type: "remote.update", ts: "2026-10-16T10:00:01Z", payload: { state: "working", task_id: "t-1" } },
      { seq: 3, type: "remote.finished", ts: "2026-10-16T10:00:09Z", payload: { state: "canceled", task_id: "t-1", duration_s: 9 } },
    ])!;
    render(<RemoteTaskCard task={task} />);
    await waitFor(() => expect(screen.getByTestId("remote-states")).toHaveTextContent("en cours")); // lang: fr-ok
    expect(screen.getByTestId("remote-final")).toHaveTextContent("annulée"); // lang: fr-ok
  });
});

describe("the badges", () => {
  it("speak French to a French reader, the code in the title", async () => {
    localStorage.setItem(LOCALE_KEY, "fr");
    render(
      <>
        <RunBadge status="running" />
        <ProjectBadge status="active" />
      </>,
    );
    expect(await screen.findByText("En cours")).toHaveAttribute("title", "running"); // lang: fr-ok
    expect(screen.getByText("Actif")).toHaveAttribute("title", "active"); // lang: fr-ok
  });

  it("speak English to the others", () => {
    localStorage.setItem(LOCALE_KEY, "en");
    render(<RunBadge status="timed_out" />);
    expect(screen.getByText("Timed out")).toBeInTheDocument();
  });
});

const SRC = join(__dirname, "../src");
/** Each prints a `.status` as the API writes it: whole as a child, handed to a badge, or its `_` taken out. */
const PRINTS = [
  />\s*\{[\w.!?]+\.status\}\s*</,
  /display=\{[\w.!?]+\.status\}/,
  /<StateBadge\s+state=\{[\w.!?]+\.status\}(?!\s+display=)/,
  /\.status\s*\.replace(All)?\(/,
];
/** Not something that runs: another noun, with words of its own to find. */
const ALLOWED = new Map([
  ["components/agents/builder.tsx", "a skill's status"],
  ["components/agents/releases.tsx", "a release's, after its own table"],
  ["components/assistants/assistant-memory.tsx", "a memory profile's"],
  ["components/assistants/installation-memory.tsx", "a memory profile's"],
]);

describe("no page prints a status code", () => {
  const offenders = new Set(
    readdirSync(SRC, { recursive: true, encoding: "utf8" })
      .filter((file) => file.endsWith(".tsx"))
      .filter((file) => {
        const source = readFileSync(join(SRC, file), "utf8");
        return PRINTS.some((pattern) => pattern.test(source));
      })
      .map((file) => relative(SRC, join(SRC, file)).replaceAll("\\", "/")),
  );

  it("beside the ones known not to be a run's", () => {
    expect([...offenders].sort()).toEqual([...ALLOWED.keys()].sort());
  });

  it("and the patterns see what they are for", () => {
    const printed = [
      "<strong>{project.status}</strong>",
      "<StateBadge state={s} display={run.data.status} />",
      '<StateBadge\n  state={run.status}\n  kind="work" />',
      'a.status.replace(/_/g, " ")',
    ];
    expect(printed.map((source) => PRINTS.findIndex((pattern) => pattern.test(source)))).toEqual([0, 1, 2, 3]);
  });
});
