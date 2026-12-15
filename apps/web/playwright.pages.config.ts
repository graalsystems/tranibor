import { defineConfig, devices } from "@playwright/test";

/**
 * A page written by a model, hostile, in real browsers (S95-15, ADR 0301): the console against the real API and its
 * content host (`tools/e2e_pages_api.py`), and servers that count what a page managed to send them
 * (`e2e-pages/listeners.ts`). The walls are the browsers' own, so the three engines are played: each is what
 * Playwright ships under that name, WebKit's Linux build and not Safari itself.
 *
 * `pnpm e2e:pages` (needs `uv` and `playwright install chromium firefox webkit`); CI runs it in the `web-pages`
 * job. `PAGES_ENGINES=chromium` plays fewer engines on a machine that does not hold the three.
 */
const port = process.env.PORT ?? "3500";
const apiPort = process.env.API_PORT ?? "8775";
const content = `http://127.0.0.1:${apiPort}`;
const engines = (process.env.PAGES_ENGINES ?? "chromium,firefox,webkit").split(",");

export default defineConfig({
  testDir: "./e2e-pages",
  timeout: 90_000,
  fullyParallel: false,
  workers: 1,
  reporter: [["list"]],
  use: { baseURL: `http://localhost:${port}`, trace: "retain-on-failure" },
  projects: [
    {
      name: "chromium",
      use: {
        ...devices["Desktop Chrome"],
        // The browser itself, without its window, rather than the smaller shell Playwright takes by default.
        channel: "chromium",
        // A camera and its permission are there for the taking: what denies them is the frame, not the machine.
        // `--disable-background-networking`, Playwright's default, also stops the early connections line 5 is about.
        launchOptions: { ignoreDefaultArgs: ["--disable-background-networking"], args: ["--use-fake-device-for-media-stream", "--use-fake-ui-for-media-stream"] },
      },
    },
    {
      name: "firefox",
      use: {
        ...devices["Desktop Firefox"],
        launchOptions: { firefoxUserPrefs: { "media.navigator.streams.fake": true, "media.navigator.permission.disabled": true } },
      },
    },
    { name: "webkit", use: { ...devices["Desktop Safari"] } },
  ].filter((project) => engines.includes(project.name)),
  webServer: [
    {
      command: `uv run python tools/e2e_pages_api.py ${apiPort} http://localhost:${port}`,
      cwd: "../..",
      url: `http://localhost:${apiPort}/healthz`,
      reuseExistingServer: !process.env.CI,
      timeout: 120_000,
    },
    {
      command: `pnpm dev -H localhost -p ${port}`,
      env: { TRANIBOR_API_URL: `http://localhost:${apiPort}`, TRANIBOR_CONTENT_ORIGIN: content },
      url: `http://localhost:${port}`,
      reuseExistingServer: !process.env.CI,
      timeout: 180_000,
    },
  ],
});
