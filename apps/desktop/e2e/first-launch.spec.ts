// The desktop app, from a bare machine to a signed-in console and a work item, through its real windows (S89-49).
//
// What S89-48 left unproved is proved here by a launch: the windows, the tray's console, the deep-link plugin, the
// label the commands see, and that the console window has no way into the app. Two modes (wdio.conf.ts): `real`
// (a container engine, the stack, the runner; Linux) and `fake` (a fake CLI beside the app and a stub console;
// Windows). The work item is filed in `real` only: it needs the stack.
import { createHash } from "node:crypto";
import { spawn } from "node:child_process";
import { browser, expect } from "@wdio/globals";
import { calls, claudeConnected } from "./support/fake-cli";
import { OWNER } from "./support/stub-console";
import { fetchInWindow, focus, gone, handleOf, invokeFromPage, isOpen } from "./support/windows";

const real = process.env.DESKTOP_E2E_MODE === "real";
const application = (browser.capabilities as { "tauri:options"?: { application?: string } })["tauri:options"]
  ?.application as string;
const OWNER_EMAIL = real ? "owner@personal.invalid" : OWNER;
// The shape of a Claude subscription token and nothing behind it (the runner refuses anything else).
const TOKEN = "sk-ant-oat01-" + createHash("sha256").update("desktop-e2e").digest("hex").repeat(2);

/** A second launch of the app, as the system does when a `tranibor://` link is opened: the running app gets it. */
function openLink(link: string): void {
  spawn(application, [link], { stdio: "ignore", detached: true }).unref();
}

describe("the desktop app, first launch to a work item", () => {
  it("asks for the owner's address on a bare machine, and sets the installation up with it", async () => {
    await focus("welcome", 120_000);
    await $("#email").setValue(OWNER_EMAIL);
    await $("button[type=submit]").click();
    // The window closes itself once the command accepted the address; `up` goes on in the background.
    await gone("welcome", 60_000);
  });

  it("opens the console on its loopback address, signed in as the owner", async () => {
    // `up` pulls and starts the stack: minutes on a real engine.
    await focus("console", real ? 20 * 60_000 : 120_000);
    await browser.waitUntil(
      async () => {
        const me = await fetchInWindow("/api/v1/me");
        return me.status === 200 && (me.body as { email?: string }).email === OWNER_EMAIL;
      },
      { timeout: 120_000, interval: 1000, timeoutMsg: "the console window is not signed in as the owner" },
    );
    // The ticket in the address was used up and removed from what the window shows.
    // Whatever a ticket looks like (the fake's, the real one's), the window holds neither a fragment nor a `ticket`.
    const shown = new URL(await browser.getUrl());
    expect(shown.hash).toBe("");
    expect(shown.href.toLowerCase()).not.toContain("ticket");
    expect(shown.search).toBe("");
  });

  it("gives the console window no way into the app's commands", async () => {
    await focus("console");
    // Neither the app's own commands nor the core's (window, event, webview, deep-link, ...) answer a page no
    // capability names. The answer must be the ACL's own refusal: a thrown error from a command that WAS reached
    // (a wrong argument) is not a refusal, and neither is a missing bridge.
    const commands = [
      "close_window",
      "submit_claude_token",
      "submit_owner_email",
      "plugin:event|listen",
      "plugin:window|close",
      "plugin:window|destroy",
      "plugin:webview|create_webview_window",
      "plugin:webview|webview_close",
      "plugin:deep-link|get_current",
    ];
    for (const command of commands) {
      const answer = await invokeFromPage(command, { token: TOKEN, email: "x@y.invalid", event: "x", handler: 0 });
      expect(`${command}: ${answer}`).toMatch(/: refused: .*(not allowed|not found)/i);
    }
    expect(await isOpen("console")).toBe(true);
    if (!real) {
      expect(claudeConnected()).toBe(false);
      expect(calls().some((line) => line.startsWith("tranibor-outpost"))).toBe(false);
    }
  });

  it("ignores a link that is not exactly tranibor://connect-claude, then opens Connect Claude for the exact one", async () => {
    expect(await isOpen("connect-claude")).toBe(false);
    for (const lookalike of [
      "tranibor://connect-claude?token=x",
      "tranibor://connect-claude/extra",
      "tranibor://connect-claude#x",
      "tranibor://Connect-Claude.evil",
    ]) {
      openLink(lookalike);
    }
    // Nothing happens, and that is only worth something if the exact link, next, does get through.
    await browser.pause(5_000);
    expect(await isOpen("connect-claude")).toBe(false);
    openLink("tranibor://connect-claude");
    await focus("connect-claude", 60_000);
  });

  it("keeps the token on the runner's standard input and closes its window", async () => {
    await focus("connect-claude");
    await $("#token").setValue(TOKEN);
    await $("button[type=submit]").click();
    await gone("connect-claude", 120_000);
    if (!real) {
      expect(claudeConnected()).toBe(true);
      const said = calls().join("\n");
      expect(said).toContain(`personal login claude stdin_bytes=${TOKEN.length}`);
      expect(said).not.toContain("LEAK");
      expect(said).not.toContain(TOKEN);
    }
  });

  (real ? it : it.skip)("files a work item in the owner's space and the runner takes it up", async () => {
    await focus("console");
    const me = (await fetchInWindow("/api/v1/me")).body as {
      id: string;
      memberships: { org?: string }[];
    };
    const orgs = new Set(me.memberships.map((membership) => membership.org).filter(Boolean));
    expect(orgs.size).toBe(1);
    const slug = "personal-" + createHash("sha256").update(me.id).digest("hex").slice(0, 12);
    const project = `${[...orgs][0]}:${slug}`;

    const filed = await fetchInWindow(`/api/v1/projects/${encodeURIComponent(project)}/work-items`, {
      method: "POST",
      body: { title: "Plan the team offsite", body: "Two days, twelve people, near Lyon, in May." },
    });
    expect(filed.status).toBe(201);
    const item = filed.body as { id: string };

    // The console window shows it.
    await browser.url(`/p/${encodeURIComponent(project)}/items/${item.id}`);
    await browser.waitUntil(async () => (await $("body").getText()).includes("Plan the team offsite"), {
      timeout: 60_000,
      timeoutMsg: "the console does not show the work item",
    });

    // The runner on this machine, on the owner's subscription, wrote the brief: the item waits for the owner.
    await browser.waitUntil(
      async () => {
        const now = await fetchInWindow(`/api/v1/work-items/${item.id}`);
        const state = (now.body as { state?: string } | null)?.state;
        if (state === "needs_human" || state === "abandoned") throw new Error(`the item went to ${state}`);
        return state === "awaiting_brief_approval";
      },
      { timeout: 10 * 60_000, interval: 3000, timeoutMsg: "the item never reached its brief" },
    );
    const runs = (await fetchInWindow(`/api/v1/work-items/${item.id}/runs`)).body as {
      items: { executed_at?: string; credential?: string }[];
    };
    expect(runs.items.length).toBeGreaterThan(0);
    for (const run of runs.items) {
      expect(run.executed_at).toMatch(/^outpost:/);
      expect(run.credential).toBe("subscription");
    }
  });

  it("is still one console window, and no other window of the app opened by itself", async () => {
    expect(await handleOf("console")).toBeDefined();
    expect(await isOpen("welcome")).toBe(false);
    expect(await isOpen("connect-claude")).toBe(false);
  });
});
