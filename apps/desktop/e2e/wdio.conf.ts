// The desktop app, driven through its real windows by `tauri-driver` (S89-49, ADR 0243 section 10).
//
//   DESKTOP_E2E_MODE=real   a real container engine, the stack and the runner: the Linux job. The CLI sidecars of
//                           the release sit beside the app and the data directory is a fresh one.
//   DESKTOP_E2E_MODE=fake   the fake CLI (`examples/tranibor_fake_cli.rs`) beside the app, a stub console on a
//                           loopback port: the Windows job, where there is no engine and no native runner.
//
//   DESKTOP_E2E_APP            the app's executable (default: the debug build of this repository)
//   DESKTOP_E2E_TAURI_DRIVER   tauri-driver (default: found on PATH)
//   DESKTOP_E2E_NATIVE_DRIVER  the platform's WebView driver, for tauri-driver's --native-driver (msedgedriver)
//
// The specs run in order, each in a session of its own and with the app started afresh: the first one is the
// first launch; the two that follow start the app with a link in its arguments.
import { spawn, type ChildProcess } from "node:child_process";
import { mkdirSync, mkdtempSync } from "node:fs";
import { createConnection } from "node:net";
import { tmpdir } from "node:os";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { browser } from "@wdio/globals";
import type { Options } from "@wdio/types";
import type { Server } from "node:http";
import { startStubConsole } from "./support/stub-console";

const here = dirname(fileURLToPath(import.meta.url));
const exe = process.platform === "win32" ? ".exe" : "";
export const MODE = process.env.DESKTOP_E2E_MODE === "real" ? "real" : "fake";
const application = resolve(
  process.env.DESKTOP_E2E_APP ?? join(here, "..", "src-tauri", "target", "debug", `tranibor-desktop${exe}`),
);
const DRIVER_PORT = 4444;
export const CONSOLE_PORT = 18700;

let driver: ChildProcess | undefined;
let stub: Server | undefined;

function listening(port: number): Promise<boolean> {
  return new Promise((done) => {
    const socket = createConnection({ port, host: "127.0.0.1" }, () => {
      socket.destroy();
      done(true);
    });
    socket.on("error", () => done(false));
  });
}

async function until<T>(what: string, probe: () => Promise<T | false>, seconds: number): Promise<T> {
  const deadline = Date.now() + seconds * 1000;
  for (;;) {
    const value = await probe();
    if (value) return value;
    if (Date.now() > deadline) throw new Error(`${what}: not ready after ${seconds} s`);
    await new Promise((later) => setTimeout(later, 250));
  }
}

const link = (suffix: string) => `tranibor://connect-claude${suffix}`;
const capability = (specs: string[], args: string[] = []) => ({
  maxInstances: 1,
  specs,
  "tauri:options": { application, args },
});

export const config: Options.Testrunner & { capabilities: unknown[] } = {
  runner: "local",
  hostname: "127.0.0.1",
  port: DRIVER_PORT,
  path: "/",
  specs: ["./first-launch.spec.ts", "./cold-start-link.spec.ts"],
  maxInstances: 1,
  capabilities: [
    capability(["./first-launch.spec.ts"]),
    // A link that STARTS the app (S89-48 left it type-checked only): exactly this one opens Connect Claude.
    capability(["./cold-start-link.spec.ts"], [link("")]),
    // A link with a query is not that link: the app opens its console and nothing else.
    capability(["./cold-start-link.spec.ts"], [link("?x=1")]),
  ],
  framework: "mocha",
  reporters: ["spec"],
  mochaOpts: { ui: "bdd", timeout: 20 * 60_000 },
  logLevel: "warn",
  connectionRetryCount: 0,

  async onPrepare() {
    process.env.DESKTOP_E2E_MODE = MODE;
    process.env.TRANIBOR_E2E_CONSOLE_PORT = String(CONSOLE_PORT);
    if (MODE === "fake") {
      // Set before tauri-driver starts: the app it launches, and the fake CLI that app launches, inherit them.
      process.env.TRANIBOR_FAKE_STATE ??= mkdtempSync(join(tmpdir(), "tranibor-fake-"));
      process.env.TRANIBOR_FAKE_CONSOLE_URL = `http://127.0.0.1:${CONSOLE_PORT}/auth/owner`;
      stub = await startStubConsole(CONSOLE_PORT);
    }
    const native = process.env.DESKTOP_E2E_NATIVE_DRIVER;
    driver = spawn(
      process.env.DESKTOP_E2E_TAURI_DRIVER ?? "tauri-driver",
      native ? ["--native-driver", native] : [],
      { stdio: [null, process.stdout, process.stderr] },
    );
    driver.on("error", (error) => {
      throw error;
    });
    await until("tauri-driver", () => listening(DRIVER_PORT), 60);
  },

  // What was on the screen when a test failed: the job uploads the directory.
  async afterTest(test, _context, result) {
    if (result.passed) return;
    const directory = join(here, "artifacts");
    mkdirSync(directory, { recursive: true });
    const name = test.title.replace(/[^a-z0-9]+/gi, "-").slice(0, 80);
    for (const handle of await browser.getWindowHandles()) {
      await browser.switchToWindow(handle);
      await browser.saveScreenshot(join(directory, `${name}-${handle.slice(-6)}.png`)).catch(() => undefined);
    }
  },

  onComplete() {
    driver?.kill();
    stub?.close();
  },
};
