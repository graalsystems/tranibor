// SPDX-License-Identifier: Apache-2.0
/**
 * The relay of an MCP server's own interface (ADR 0353): the one script of the shell that holds it, built by
 * `pnpm page:kit` into `/libs/interface-<version>.js`.
 *
 * The interface speaks to its parent window, which is the shell, and the console speaks to the shell's. This carries
 * each message to the other side and reads none: what a message may say, and what is done about it, is the console's
 * to decide (`apps/web/src/lib/interface-bridge.ts`). It hears two windows only: its own frame's, and its parent when
 * the message comes from the console named on this script's element.
 */
/** The console's origin, which the content host writes on this script's element. */
const CONSOLE = document.currentScript.dataset.console;

addEventListener("message", (event) => {
  const frame = document.querySelector("iframe")?.contentWindow;
  if (!frame) return;
  if (event.source === frame) parent.postMessage(event.data, CONSOLE);
  // The frame's origin is opaque: no address names it, and it is the only window this one holds.
  else if (event.source === parent && event.origin === CONSOLE)
    frame.postMessage(event.data, "*");
});
