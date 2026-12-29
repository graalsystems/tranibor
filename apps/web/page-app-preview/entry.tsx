// SPDX-License-Identifier: Apache-2.0
/**
 * What `tranibor app preview` runs in the browser (S112-42): the app's own frame and blocks, the ones of the
 * product, over the local server's routes. It asks the server every second whether a file was saved, and shows
 * what is wrong in place of the screen. Built by `scripts/build-app-preview.mts`; this file is the preview's own,
 * its words are English and are never part of an app.
 */
import { createRoot } from "react-dom/client";
import { Account } from "@/components/apps/shell/account";
import { SignedApp } from "@/components/apps/shell/frame";
import { ScreenView } from "@/components/apps/shell/screen-view";
import { usePathname } from "./navigation";
import { pages } from "./page";

export type PreviewState = {
  version: number;
  org: string;
  app: string | null;
  problems: { file: string; line: number; message: string }[];
  /** Screen id → the page the app draws for it. */
  pages: Record<string, string>;
};

export const ASK_AGAIN_MS = 1000;

function App({ org, app }: { org: string; app: string }) {
  // /a/{org}/{app}/s/{screen} or /a/{org}/{app}/account
  const [, , , , what, screen] = usePathname().split("/");
  return (
    <SignedApp org={org} app={app}>
      {what === "account" ? <Account /> : <ScreenView id={screen ? decodeURIComponent(screen) : undefined} />}
    </SignedApp>
  );
}

export function Problems({ problems }: { problems: PreviewState["problems"] }) {
  return (
    <main className="mx-auto flex max-w-2xl flex-col gap-3 p-4">
      <h1 className="text-xl font-semibold text-ink">The plugin is not valid</h1>
      <p className="text-ink-muted">Save a corrected file: this page reloads.</p>
      <ul className="flex flex-col gap-2">
        {problems.map((problem, index) => (
          <li key={index} className="rounded-md border border-line p-3 [overflow-wrap:anywhere]">
            <code className="font-semibold text-danger-text">
              {problem.file}:{problem.line}
            </code>
            <p>{problem.message}</p>
          </li>
        ))}
      </ul>
    </main>
  );
}

const read = async (): Promise<PreviewState> => (await fetch("/_preview/state", { cache: "no-store" })).json();

async function main() {
  // Light or dark as the machine says, as `mode-script.ts` does it in the app: the policy allows no inline script.
  const light = window.matchMedia("(prefers-color-scheme: light)");
  const mode = () => document.documentElement.setAttribute("data-mode", light.matches ? "light" : "dark");
  mode();
  light.addEventListener("change", mode);

  const state = await read();
  Object.assign(pages, state.pages);
  const root = createRoot(document.getElementById("root")!);
  root.render(
    state.problems.length > 0 || !state.app ? (
      <Problems problems={state.problems} />
    ) : (
      <App org={state.org} app={state.app} />
    ),
  );
  const ask = () => {
    read()
      .then((next) => {
        if (next.version !== state.version) window.location.reload();
        else window.setTimeout(ask, ASK_AGAIN_MS);
      })
      // The server was stopped, or is starting again.
      .catch(() => window.setTimeout(ask, ASK_AGAIN_MS));
  };
  window.setTimeout(ask, ASK_AGAIN_MS);
}

void main();
