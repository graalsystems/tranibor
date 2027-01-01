// SPDX-License-Identifier: Apache-2.0
"use client";

/**
 * The only client module the root layout names (S112-30). The bundler gives every page under a layout the
 * scripts of all the client modules that layout names, drawn or not: with the console's providers named
 * there, a page under `/a/` downloaded the console's catalogue and session, about 1,340 kB. Behind this
 * boundary they are loaded when the console is drawn, still on the server too.
 */
import dynamic from "next/dynamic";

export const LazyConsoleRoot = dynamic(() => import("./console-root"));
