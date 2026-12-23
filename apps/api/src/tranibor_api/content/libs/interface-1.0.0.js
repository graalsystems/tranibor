/*! Tranibor interface relay 1.0.0 (ADR 0353). Licence: interface-1.0.0.LICENSE.txt */
"use strict";
(() => {
  // scripts/page-libs/interface.js
  var CONSOLE = document.currentScript.dataset.console;
  addEventListener("message", (event) => {
    const frame = document.querySelector("iframe")?.contentWindow;
    if (!frame) return;
    if (event.source === frame) parent.postMessage(event.data, CONSOLE);
    else if (event.source === parent && event.origin === CONSOLE)
      frame.postMessage(event.data, "*");
  });
})();
