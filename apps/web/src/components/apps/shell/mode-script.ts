// SPDX-License-Identifier: Apache-2.0
/**
 * Light or dark as the phone says, set before the first paint (the root layout writes it with the request's
 * nonce). A person of an app has no choice stored by the console to read.
 */
export const APP_MODE_SCRIPT =
  '(function(){var m=window.matchMedia("(prefers-color-scheme: light)");function s(){document.documentElement.setAttribute("data-mode",m.matches?"light":"dark")}s();m.addEventListener("change",s)})()';
