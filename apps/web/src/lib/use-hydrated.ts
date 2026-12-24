// SPDX-License-Identifier: Apache-2.0
"use client";

import { useSyncExternalStore } from "react";

const noSubscription = () => () => {};
const onClient = () => true;
const onServer = () => false;

/**
 * False on the server and through hydration, true right after, and at once on any later mount. What
 * only the browser knows (its clipboard, its address, its lists of currencies) is drawn from then:
 * drawn during hydration it differs from the server's HTML, and React throws the whole tree away
 * (error #418).
 */
export function useHydrated(): boolean {
  return useSyncExternalStore(noSubscription, onClient, onServer);
}
