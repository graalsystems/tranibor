// SPDX-License-Identifier: Apache-2.0
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { activate, COMMANDS } from "../src/extension";
import { redact } from "../src/log";
import { VIEWS } from "../src/views";
import { secretKey } from "../src/session";
import { FakeApi } from "./fakes/api";
import { extensionContext, fake } from "./fakes/vscode";
import type * as vscode from "vscode";

interface Manifest {
  contributes: { views: Record<string, { id: string }[]>; commands: { command: string }[] };
  activationEvents: string[];
}

const manifest = JSON.parse(
  readFileSync(resolve(import.meta.dirname, "../package.json"), "utf-8"),
) as Manifest;

function start(): ReturnType<typeof extensionContext> {
  const context = extensionContext("1.2.3");
  activate(context as unknown as vscode.ExtensionContext);
  return context;
}

beforeEach(() => {
  fake.reset();
});

describe("activation", () => {
  it("registers a provider for every view the manifest declares, and only those", () => {
    start();
    const declared = (manifest.contributes.views.tranibor ?? []).map((v) => v.id).sort();
    expect([...fake.treeViews.keys()].sort()).toEqual(declared);
    expect(declared).toEqual(Object.values(VIEWS).sort());
  });

  it("registers every command the manifest declares", () => {
    start();
    const declared = manifest.contributes.commands.map((c) => c.command).sort();
    expect([...fake.commands.keys()].sort()).toEqual(declared);
    expect(declared).toEqual(Object.values(COMMANDS).sort());
  });

  it("disposes what it registered with the context", () => {
    const context = start();
    for (const item of context.subscriptions) item.dispose();
    expect(fake.treeViews.size).toBe(0);
    expect(fake.commands.size).toBe(0);
  });

  it("writes to its own output channel, which the log command shows", async () => {
    start();
    const channel = fake.outputs.get("Tranibor");
    expect(channel?.lines).toEqual(["Tranibor 1.2.3 activated"]);
    await fake.commands.get(COMMANDS.showLog)?.();
    expect(channel?.shown).toBe(true);
  });
});

describe("the log", () => {
  it.each([
    ["Authorization: Bearer chg_abc-DEF_123", "Authorization: Bearer ***"],
    ["bearer eyJhbGciOi.payload.sig refused", "bearer *** refused"],
    ["token chg_abc-DEF_123 expired", "token *** expired"],
    ["GET /api/v1/me → 200", "GET /api/v1/me → 200"],
  ])("masks credentials: %j", (line, expected) => {
    expect(redact(line)).toBe(expected);
  });
});

describe("working on a work item from the editor (ADR 0344)", () => {
  let api: FakeApi;

  beforeEach(async () => {
    api = await FakeApi.start();
    fake.settings.set("tranibor.instanceUrl", api.url);
  });

  afterEach(async () => {
    await api.stop();
  });

  function signedIn(): void {
    const context = extensionContext("1.2.3");
    context.stored.set(
      secretKey(new URL(api.url).origin),
      JSON.stringify({
        id: "ada",
        origin: new URL(api.url).origin,
        kind: "api-token",
        credential: "chg_t",
        email: "ada@example.com",
        displayName: "Ada",
      }),
    );
    activate(context as unknown as vscode.ExtensionContext);
  }

  const node = { kind: "work-item", workItem: { id: "wi-1", key: "FON-123" } };

  it("opens `tranibor code --item KEY` in a terminal of the editor, for the node it was invoked on", async () => {
    start();
    await fake.commands.get(COMMANDS.workLocally)?.(node);
    expect(fake.terminals).toHaveLength(1);
    expect(fake.terminals[0]?.name).toBe("Tranibor: FON-123");
    expect(fake.terminals[0]?.shown).toBe(true);
    expect(fake.terminals[0]?.sent).toEqual(["tranibor code --item FON-123"]);
  });

  it("uses the id when the item has no key, and asks for one when invoked from the palette", async () => {
    start();
    await fake.commands.get(COMMANDS.workLocally)?.({ workItem: { id: "wi-9", key: undefined } });
    expect(fake.terminals[0]?.sent).toEqual(["tranibor code --item wi-9"]);
    fake.inputs.push(" FON-7 ");
    await fake.commands.get(COMMANDS.workLocally)?.();
    expect(fake.terminals[1]?.sent).toEqual(["tranibor code --item FON-7"]);
    const validate = fake.inputBoxes[0]?.validateInput as (value: string) => string | undefined;
    expect(validate("FON-7")).toBeUndefined();
    expect(validate("a; b")).toContain("key");
  });

  it("opens no terminal when the person escapes the question", async () => {
    start();
    fake.inputs.push(undefined);
    await fake.commands.get(COMMANDS.workLocally)?.();
    expect(fake.terminals).toHaveLength(0);
  });

  it("shows the handoff the platform serves, read with the person's own credential", async () => {
    api.json("GET", "/api/v1/work-items/FON-123/handoff", {
      work_item_id: "wi-1",
      key: "FON-123",
      title: "Renew the lease",
      state: "implement",
      state_display: "Implementing",
      paused: false,
      fields: {},
      workspace: null,
      specification: "Renew on the first.",
      recap: null,
      refused_gates: [{ name: "tests_pass", detail: "2 failed", annotations: [] }],
      check_log: { lines: ["FAILED a.py"], truncated: false, ref: null },
      pending_question: null,
      held_by: null,
      last_run: null,
    });
    signedIn();
    await fake.commands.get(COMMANDS.showHandoff)?.(node);
    const read = api.requests.find((r) => r.path === "/api/v1/work-items/FON-123/handoff");
    expect(read?.headers.authorization).toBe("Bearer chg_t");
    expect(fake.documents).toHaveLength(1);
    expect(fake.documents[0]?.language).toBe("markdown");
    expect(fake.documents[0]?.content).toContain("Renew on the first.");
    expect(fake.documents[0]?.content).toContain("- **tests_pass**: 2 failed");
  });

  it("says in the platform's words when it refuses the handoff", async () => {
    api.json(
      "GET",
      "/api/v1/work-items/FON-123/handoff",
      { title: "Forbidden", detail: "taking a work item over needs at least the developer role" },
      403,
    );
    signedIn();
    await fake.commands.get(COMMANDS.showHandoff)?.(node);
    expect(fake.documents).toHaveLength(0);
    expect(fake.messages.at(-1)?.level).toBe("error");
    expect(fake.messages.at(-1)?.text).toContain("needs at least the developer role");
  });

  it("asks to sign in when nobody is", async () => {
    fake.settings.set("tranibor.instanceUrl", "");
    start();
    await fake.commands.get(COMMANDS.showHandoff)?.(node);
    expect(fake.executed.some((e) => e.id === COMMANDS.signIn)).toBe(true);
    expect(fake.documents).toHaveLength(0);
  });

  it("offers both commands on a work item of the Live view, and on nothing else", () => {
    const menus = (
      manifest as unknown as { contributes: { menus: Record<string, { command: string; when: string }[]> } }
    ).contributes.menus["view/item/context"];
    expect(menus?.map((m) => m.command).sort()).toEqual([COMMANDS.showHandoff, COMMANDS.workLocally]);
    expect(menus?.every((m) => m.when.endsWith("viewItem == work-item"))).toBe(true);
  });
});
