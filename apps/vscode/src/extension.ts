// SPDX-License-Identifier: Apache-2.0
/**
 * The Tranibor extension: a developer surface of the platform (ADR 0155). It shows what the platform serves
 * and runs nothing on the person's machine.
 */
import type { WorkItemHandoff } from "@tranibor/contracts/api";
import * as vscode from "vscode";
import { TraniborClient } from "./api/client";
import { AUTH_LABEL, AUTH_TYPE, TraniborAuthProvider } from "./auth";
import { handoffMarkdown, isWorkItemReference, localCommand } from "./code/handoff";
import { LiveFeed } from "./live/feed";
import { LiveTree, statusText } from "./live/view";
import { redact } from "./log";
import { SessionStore } from "./session";
import { EmptyTree, VIEWS } from "./views";

export const COMMANDS = {
  showLog: "tranibor.showLog",
  signIn: "tranibor.signIn",
  signOut: "tranibor.signOut",
  workLocally: "tranibor.workLocally",
  showHandoff: "tranibor.showHandoff",
} as const;

/** How often elapsed times are redrawn while something runs. */
export const TICK_MS = 5_000;

function setting(key: "instanceUrl" | "organisation"): string {
  const value = vscode.workspace.getConfiguration("tranibor").get<string>(key, "");
  // former name, read until 0.32.0 (ADR 0226): a setting written under `choregos.*` before 0.30.0.
  return value || vscode.workspace.getConfiguration("choregos").get<string>(key, "");
}

export function instanceUrl(): string {
  return setting("instanceUrl");
}

export function sleep(ms: number, signal: AbortSignal): Promise<void> {
  return new Promise((resolve) => {
    const timer = setTimeout(resolve, ms);
    signal.addEventListener(
      "abort",
      () => {
        clearTimeout(timer);
        resolve();
      },
      { once: true },
    );
  });
}

/** The work item a command acts on: the one of the tree node it was invoked from, else the one the person types. */
async function workItemReference(node: unknown, prompt: string): Promise<string | undefined> {
  const given = (node as { workItem?: { id: string; key: string | undefined } } | undefined)?.workItem;
  if (given) return given.key ?? given.id;
  const typed = await vscode.window.showInputBox({
    prompt: `${prompt}: its key (FON-123) or id`,
    validateInput: (value) =>
      isWorkItemReference(value.trim()) ? undefined : "A key such as FON-123, or an id",
  });
  return typed?.trim() || undefined;
}

export interface Extension {
  auth: TraniborAuthProvider;
  feed: LiveFeed;
  live: LiveTree;
  status: vscode.StatusBarItem;
}

export function activate(context: vscode.ExtensionContext): Extension {
  const log = vscode.window.createOutputChannel("Tranibor", { log: true });
  context.subscriptions.push(log);
  const write = (line: string): void => {
    log.info(redact(line));
  };
  const manifest = context.extension.packageJSON as { version?: unknown };
  const version = String(manifest.version);
  const userAgent = `tranibor-vscode/${version}`;

  const auth = new TraniborAuthProvider({
    store: new SessionStore(context.secrets),
    instanceUrl,
    userAgent,
    log: write,
  });
  const client = async (): Promise<TraniborClient | undefined> => {
    const session = await auth.current();
    if (!session) return undefined;
    return new TraniborClient({
      instanceUrl: session.origin,
      credential: () => auth.current().then((s) => s?.credential),
      userAgent,
      log: write,
    });
  };
  const feed = new LiveFeed({
    client,
    organisation: () => setting("organisation"),
    sleep,
    log: write,
  });
  const live = new LiveTree(feed);
  const liveView = vscode.window.createTreeView(VIEWS.live, { treeDataProvider: live });
  const status = vscode.window.createStatusBarItem("tranibor.status", vscode.StatusBarAlignment.Left, 50);
  status.name = "Tranibor";
  const draw = (): void => {
    liveView.message = live.message() ?? "";
    const { text, tooltip } = statusText(feed);
    status.text = text;
    status.tooltip = tooltip;
    status.command = feed.state.kind === "signed-out" ? COMMANDS.signIn : "workbench.view.extension.tranibor";
    status.show();
  };
  const restart = (): void => {
    void feed.restart().then(draw);
  };
  const tick = setInterval(() => {
    if (feed.model.running() > 0) live.refresh();
  }, TICK_MS);

  context.subscriptions.push(
    auth,
    vscode.authentication.registerAuthenticationProvider(AUTH_TYPE, AUTH_LABEL, auth, {
      supportsMultipleAccounts: false,
    }),
    auth.onDidChangeSessions(restart),
    vscode.workspace.onDidChangeConfiguration((event) => {
      // `choregos.*`: former name, read until 0.32.0 (ADR 0226).
      if (
        event.affectsConfiguration("tranibor.instanceUrl") ||
        event.affectsConfiguration("choregos.instanceUrl")
      ) {
        auth.instanceChanged();
      } else if (
        event.affectsConfiguration("tranibor.organisation") ||
        event.affectsConfiguration("choregos.organisation")
      ) {
        restart();
      }
    }),
    live,
    liveView,
    status,
    feed.onDidChange(draw),
    { dispose: () => void feed.stop() },
    {
      dispose: () => {
        clearInterval(tick);
      },
    },
  );
  for (const id of [VIEWS.decisions, VIEWS.elsewhere]) {
    context.subscriptions.push(vscode.window.createTreeView(id, { treeDataProvider: new EmptyTree() }));
  }
  context.subscriptions.push(
    vscode.commands.registerCommand(COMMANDS.showLog, () => {
      log.show(true);
    }),
    vscode.commands.registerCommand(COMMANDS.signIn, async () => {
      if (!instanceUrl()) {
        await vscode.commands.executeCommand("workbench.action.openSettings", "tranibor.instanceUrl");
        return;
      }
      await vscode.authentication.getSession(AUTH_TYPE, [], { createIfNone: true });
    }),
    vscode.commands.registerCommand(COMMANDS.workLocally, async (node?: unknown) => {
      const reference = await workItemReference(node, "Work on this work item locally");
      if (!reference) return;
      // The CLI does the session (ADR 0344); the editor only gives it a terminal, in the workspace's clone.
      const terminal = vscode.window.createTerminal({ name: `Tranibor: ${reference}` });
      terminal.show();
      terminal.sendText(localCommand(reference));
    }),
    vscode.commands.registerCommand(COMMANDS.showHandoff, async (node?: unknown) => {
      const reference = await workItemReference(node, "Show a work item's handoff");
      if (!reference) return;
      const api = await client();
      if (!api) {
        await vscode.commands.executeCommand(COMMANDS.signIn);
        return;
      }
      try {
        const handoff = await api.get<WorkItemHandoff>(
          `/work-items/${encodeURIComponent(reference)}/handoff`,
        );
        const document = await vscode.workspace.openTextDocument({
          language: "markdown",
          content: handoffMarkdown(handoff),
        });
        await vscode.window.showTextDocument(document, { preview: true });
      } catch (error) {
        // The platform's own words: a 403 says the person may not take the item over, a 404 that it is not theirs.
        await vscode.window.showErrorMessage(
          `Tranibor: ${error instanceof Error ? error.message : String(error)}`,
        );
      }
    }),
    vscode.commands.registerCommand(COMMANDS.signOut, async () => {
      const stored = await auth.current();
      if (stored) await auth.removeSession(stored.id);
    }),
  );
  write(`Tranibor ${version} activated`);
  draw();
  restart();
  return { auth, feed, live, status };
}

export function deactivate(): void {
  // Everything is disposed through `context.subscriptions`.
}
