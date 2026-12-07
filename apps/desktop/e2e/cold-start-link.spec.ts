// A link that STARTS the app (S89-49; S89-48 handled it in `main.rs` and only type-checked it). On Linux and
// Windows the system passes the link in the app's arguments, and the deep-link plugin has read it before the
// app's own listener exists: the app asks for it. wdio.conf.ts starts this spec twice, with the exact link and
// with a link that carries a query.
//
// The installation is already set up and running by `first-launch.spec.ts`, so the app opens its console.
import { browser, expect } from "@wdio/globals";
import { focus, isOpen } from "./support/windows";

const args = (browser.capabilities as { "tauri:options"?: { args?: string[] } })["tauri:options"]?.args ?? [];
const link = args.find((argument) => argument.startsWith("tranibor://")) ?? "";
const exact = link === "tranibor://connect-claude";

describe(`the app started with ${link || "no link"}`, () => {
  it("opens its console", async () => {
    await focus("console", 20 * 60_000);
  });

  it(exact ? "opens Connect Claude" : "ignores the link and opens no window for it", async () => {
    expect(link).not.toBe("");
    if (exact) {
      await focus("connect-claude", 60_000);
    } else {
      // The console is open already, so the app had its chance; wait out the plugin's own delivery as well.
      await browser.pause(5_000);
      expect(await isOpen("connect-claude")).toBe(false);
    }
  });
});
