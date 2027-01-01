// SPDX-License-Identifier: Apache-2.0
/** `next/navigation` for the preview, which has no Next: the address bar and nothing more. */
import { useMemo, useSyncExternalStore } from "react";

const MOVED = "preview:moved";

export function go(to: string, replace = false) {
  window.history[replace ? "replaceState" : "pushState"](null, "", to);
  window.dispatchEvent(new Event(MOVED));
}

function subscribe(changed: () => void) {
  window.addEventListener("popstate", changed);
  window.addEventListener(MOVED, changed);
  return () => {
    window.removeEventListener("popstate", changed);
    window.removeEventListener(MOVED, changed);
  };
}

export const usePathname = () => useSyncExternalStore(subscribe, () => window.location.pathname);

export function useRouter() {
  return useMemo(
    () => ({
      push: (to: string) => go(to),
      replace: (to: string) => go(to, true),
      back: () => window.history.back(),
      refresh: () => window.location.reload(),
    }),
    [],
  );
}
