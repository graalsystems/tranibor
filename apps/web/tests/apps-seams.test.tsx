// SPDX-License-Identifier: Apache-2.0
/**
 * The seams of apps (S112-12): who draws what, what the browser keeps, a 401 under `/a/`, the demo's
 * answers and the catalogues.
 */
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { AppBlock, AppScreen, MyApp } from "@tranibor/contracts/api";

const APP = { org: "acme", slug: "north", screens: [] } as unknown as MyApp;
const block = (type: AppBlock["type"]): AppBlock => ({ id: "b", type });

afterEach(() => {
  vi.doUnmock("@/components/apps/blocks/block-view");
  vi.doUnmock("@/components/apps/start/start-block");
  vi.doUnmock("@/components/apps/conversation/conversation-block");
  vi.doUnmock("@/components/apps/app-page");
  vi.doUnmock("@/components/apps/phone-settings");
  vi.unstubAllGlobals();
  vi.resetModules();
});

describe("the registry of who draws what", () => {
  it("draws nothing while the stories have not come", async () => {
    const registry = await import("@/components/apps/registry");
    const stubs = [
      await import("@/components/apps/blocks/block-view"),
      await import("@/components/apps/start/start-block"),
      await import("@/components/apps/conversation/conversation-block"),
      await import("@/components/apps/app-page"),
      await import("@/components/apps/phone-settings"),
    ];
    expect(stubs).toHaveLength(5);
    const { container } = render(
      <>
        <registry.BlockView
          org="acme"
          app={APP}
          screen="today"
          block={block("list")}
        />
        <registry.PhoneSettings org="acme" app={APP} />
      </>,
    );
    await new Promise((resolve) => setTimeout(resolve, 0));
    expect(container).toBeEmptyDOMElement();
  });

  it("loads each story's own file, with the props it was given", async () => {
    vi.doMock("@/components/apps/blocks/block-view", () => ({
      BlockView: ({ screen: at, block: b }: { screen: string; block: AppBlock }) => (
        <p>{`block ${at} ${b.type}`}</p>
      ),
    }));
    vi.doMock("@/components/apps/start/start-block", () => ({
      StartBlock: ({ block: b }: { block: AppBlock }) => <p>{`start ${b.type}`}</p>,
    }));
    vi.doMock("@/components/apps/conversation/conversation-block", () => ({
      ConversationBlock: ({ app }: { app: MyApp }) => <p>{`talk ${app.slug}`}</p>,
    }));
    vi.doMock("@/components/apps/app-page", () => ({
      AppPage: ({ screen: s }: { screen: AppScreen }) => <p>{`page ${s.id}`}</p>,
    }));
    vi.doMock("@/components/apps/phone-settings", () => ({
      PhoneSettings: ({ org }: { org: string }) => <p>{`phone ${org}`}</p>,
    }));
    vi.resetModules();
    const registry = await import("@/components/apps/registry");
    const props = { org: "acme", app: APP, screen: "today" };
    render(
      <>
        <registry.BlockView {...props} block={block("list")} />
        <registry.StartBlock {...props} block={block("start")} />
        <registry.ConversationBlock {...props} block={block("conversation")} />
        <registry.AppPage
          org="acme"
          app={APP}
          screen={{ id: "new", title: "New", blocks: [], read_at: "" }}
        />
        <registry.PhoneSettings org="acme" app={APP} />
      </>,
    );
    for (const text of [
      "block today list",
      "start start",
      "talk north",
      "page new",
      "phone acme",
    ])
      expect(await screen.findByText(text)).toBeInTheDocument();
  });

  it("is the only file that names them", () => {
    const registry = readFileSync(
      join(import.meta.dirname, "../src/components/apps/registry.tsx"),
      "utf8",
    );
    for (const path of [
      "./blocks/block-view",
      "./start/start-block",
      "./conversation/conversation-block",
      "./app-page",
      "./phone-settings",
    ])
      expect(registry).toContain(`import("${path}")`);
  });
});

describe("what an app keeps in the browser", () => {
  it("is named by its organisation, its app and itself, under one prefix for the app", async () => {
    const { appStoredName, appStoredPrefix } = await import("@/lib/stored-names");
    const name = appStoredName("acme", "north", "draft.new");
    expect(name.startsWith("tranibor.")).toBe(true);
    expect(name.startsWith(appStoredPrefix("acme", "north"))).toBe(true);
    // Clearing one app clears no other, whatever their names share.
    expect(
      appStoredName("acme", "north-two", "x").startsWith(
        appStoredPrefix("acme", "north"),
      ),
    ).toBe(false);
    expect(appStoredName("a", "b/c", "x")).not.toBe(
      appStoredName("a/b", "c", "x"),
    );
  });
});

describe("a 401 on an app's own routes", () => {
  async function at401(path: string) {
    const assign = vi.fn();
    vi.stubGlobal("location", {
      pathname: path,
      search: "",
      origin: "https://console.test",
      assign,
    });
    vi.stubGlobal(
      "fetch",
      vi.fn(async () =>
        Response.json(
          { title: "Sign in again", code: "code_required" },
          { status: 401 },
        ),
      ),
    );
    return assign;
  }

  it("is the caller's to show, for every call of a person and of the public", async () => {
    const assign = await at401("/a/acme/north/s");
    const { appApi, publicAppApi } = await import("@/lib/apps/api");
    const calls = [
      () => appApi.me("acme", "north"),
      () => appApi.itemFile("acme", "north", "i", "f", { screen: "s", block: "b" }),
      () => appApi.decide("acme", "north", "i", {} as never, "key"),
      () => appApi.upload("acme", "north", new Blob(["x"]), "x.png"),
      () => publicAppApi.signIn("acme", "north", {} as never),
    ];
    for (const call of calls)
      await expect(call()).rejects.toMatchObject({
        status: 401,
        problem: { code: "code_required" },
      });
    expect(assign).not.toHaveBeenCalled();
  });

  it("asks for no console re-authentication either", async () => {
    const assign = await at401("/a/acme/north/s");
    vi.stubGlobal(
      "fetch",
      vi.fn(async () =>
        Response.json({ errors: [{ error: "step_up_required" }] }, { status: 401 }),
      ),
    );
    const { appApi } = await import("@/lib/apps/api");
    await expect(appApi.me("acme", "north")).rejects.toMatchObject({ status: 401 });
    expect(assign).not.toHaveBeenCalled();
  });

  it("leaves the console as it was, its administrator's page of apps included", async () => {
    const assign = await at401("/admin/apps");
    const { orgAppApi } = await import("@/lib/apps/api");
    await expect(orgAppApi.installations("acme")).rejects.toMatchObject({ status: 401 });
    await expect(orgAppApi.usage("acme", "2026-12")).rejects.toMatchObject({ status: 401 });
    expect(assign).toHaveBeenCalledTimes(2);
    expect(String(assign.mock.calls[0]?.[0])).toBe(
      "https://console.test/login?next=%2Fadmin%2Fapps",
    );
  });
});

describe("the demo's answers for an app", () => {
  it("serves one app to two customers, each with its own work", async () => {
    const { mockApi } = await import("@/mocks/data");
    const north = await mockApi<MyApp>("/me/apps/acme/north-workshop");
    const south = await mockApi<MyApp>("/me/apps/acme/south-workshop");
    expect([north.name, south.name]).toEqual(["Field desk", "Field desk"]);
    expect(north.customer).not.toBe(south.customer);
    const titles = async (app: string) => {
      const read = await mockApi<AppScreen>(`/me/apps/acme/${app}/screens/reminders`);
      return read.blocks.flatMap((b) => (b.cards ?? []).map((c) => c.title));
    };
    const [a, b] = [await titles("north-workshop"), await titles("south-workshop")];
    expect(a.length).toBeGreaterThan(0);
    expect(a.filter((title) => b.includes(title))).toEqual([]);
  });

  it("reads each screen, block and card it announces, and takes a decision once", async () => {
    const { mockApi } = await import("@/mocks/data");
    const base = "/me/apps/acme/north-workshop";
    const app = await mockApi<MyApp>(base);
    for (const entry of app.screens) {
      const read = await mockApi<AppScreen>(`${base}/screens/${entry.id}`);
      for (const b of read.blocks)
        expect(await mockApi<AppBlock>(`${base}/screens/${entry.id}/blocks/${b.id}`)).toEqual(b);
    }
    const read = await mockApi<AppScreen>(`${base}/screens/reminders`);
    const card = read.blocks[0]!.cards![0]!;
    const from = "screen=reminders&block=to-send";
    expect(await mockApi(`${base}/items/${card.item}?${from}`)).toEqual(card);
    const body = JSON.stringify({ choice: "send" });
    await mockApi(`${base}/items/${card.item}/decisions`, { method: "POST", body });
    await expect(
      mockApi(`${base}/items/${card.item}/decisions`, { method: "POST", body }),
    ).rejects.toMatchObject({ status: 409 });
    const after = await mockApi<MyApp>(base);
    expect(after.screens.find((s) => s.id === "reminders")!.waiting).toBe(
      app.screens.find((s) => s.id === "reminders")!.waiting - 1,
    );
    await expect(mockApi("/me/apps/acme/nobody")).rejects.toMatchObject({ status: 404 });
    await expect(mockApi("/public/apps/acme/south-workshop")).resolves.toMatchObject({
      name: "Field desk",
    });
  });

  it("is absent from a live build under the same names", async () => {
    const absent = (await import("@/mocks/absent")) as Record<string, unknown>;
    const apps = await import("@/mocks/apps");
    for (const name of Object.keys(apps)) expect(absent).toHaveProperty(name);
    const config = readFileSync(join(import.meta.dirname, "../next.config.mjs"), "utf8");
    expect(config).toContain('"@/mocks/apps": "./src/mocks/absent.ts"');
  });
});
