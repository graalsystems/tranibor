// SPDX-License-Identifier: Apache-2.0
"use client";

/**
 * The session of a person of an app (S112-30): `getMyApp`, read again on a signal of the stream, on return
 * to the page and every two minutes, and whether the network answers. Nothing here reads `/me`, and a
 * refusal leads to the app's own pages, never the console's.
 */
import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
  type ReactNode,
} from "react";
import { useRouter } from "next/navigation";
import type { AppScreen, MyApp } from "@tranibor/contracts/api";
import { ApiError, IS_MOCK } from "@/lib/api";
import { appApi } from "./api";

export const READ_AGAIN_MS = 120_000;
/** While the network does not answer: soon enough that the line goes away when it comes back. */
export const READ_AGAIN_OFFLINE_MS = 10_000;

/** The address of a page of an app. */
export function appPath(org: string, app: string, page = "s"): string {
  return `/a/${encodeURIComponent(org)}/${encodeURIComponent(app)}/${page}`;
}

/** No answer from the server: the network, or what stands before it. */
export function isNoNetwork(error: unknown): boolean {
  return !(error instanceof ApiError) || [502, 503, 504].includes(error.status);
}

export type AppState =
  | { kind: "loading" }
  | { kind: "ready"; me: MyApp }
  | { kind: "notOpen" }
  | { kind: "suspended"; partner: string }
  | { kind: "failed"; noNetwork: boolean };

export type AppSessionValue = {
  org: string;
  app: string;
  state: AppState;
  /** Grows each time what is shown must be read again. */
  tick: number;
  online: boolean;
  /** When something was last read from the server. */
  readAt: Date | null;
  /** Every read of the app says how it went; a 401 goes to the app's sign-in. */
  report: (error?: unknown) => void;
  readAgain: () => void;
  /** The screens already read, for coming back to one. Gone with the session: the next person reads anew. */
  screens: Map<string, AppScreen>;
};

const Session = createContext<AppSessionValue | null>(null);

export function useAppSession(): AppSessionValue {
  const value = useContext(Session);
  if (!value) throw new Error("useAppSession needs an AppSessionProvider above it");
  return value;
}

/** `tick`, for a block that keeps its own reading: 0 outside a session, alone in a test. */
export function useTick(): number {
  return useContext(Session)?.tick ?? 0;
}

const nothing = () => {};

/** `readAgain`, for a block: one drawn outside a session, alone in a test, has nothing to read again. */
export function useReadAgain(): () => void {
  return useContext(Session)?.readAgain ?? nothing;
}

export function AppSessionProvider({
  org,
  app,
  children,
}: {
  org: string;
  app: string;
  children: ReactNode;
}) {
  const router = useRouter();
  const [state, setState] = useState<AppState>({ kind: "loading" });
  const [tick, setTick] = useState(0);
  const [online, setOnline] = useState(true);
  const [readAt, setReadAt] = useState<Date | null>(null);
  const readAgain = useCallback(() => setTick((n) => n + 1), []);
  const [screens] = useState(() => new Map<string, AppScreen>());

  const report = useCallback(
    (error?: unknown) => {
      if (error === undefined) {
        setOnline(true);
        setReadAt(new Date());
      } else if (error instanceof ApiError && error.status === 401) {
        router.replace(appPath(org, app, "sign-in"));
      } else if (error instanceof ApiError && error.status === 409 && error.problem.code === "app_suspended") {
        setState({ kind: "suspended", partner: error.problem.detail ?? "" });
      } else if (isNoNetwork(error)) {
        setOnline(false);
      }
    },
    [org, app, router],
  );

  useEffect(() => {
    let wanted = true;
    appApi.me(org, app).then(
      (me) => {
        // Even a read a newer one has replaced shows that the network answers: on a slow one, where each
        // read outlasts the pause between two, the line would otherwise never go.
        report();
        if (!wanted) return;
        // The same answer keeps the same object: nothing under it is drawn again for nothing.
        setState((before) =>
          before.kind === "ready" && JSON.stringify(before.me) === JSON.stringify(me)
            ? before
            : { kind: "ready", me },
        );
      },
      (error: unknown) => {
        if (!wanted) return;
        report(error);
        if (error instanceof ApiError && error.status === 404) setState({ kind: "notOpen" });
        else if (!(error instanceof ApiError && (error.status === 401 || error.status === 409)))
          // What was already read stays on the screen.
          setState((before) =>
            before.kind === "ready" ? before : { kind: "failed", noNetwork: isNoNetwork(error) },
          );
      },
    );
    return () => {
      wanted = false;
    };
  }, [org, app, tick, report]);

  useEffect(() => {
    const onReturn = () => {
      if (document.visibilityState === "visible") readAgain();
    };
    const lost = () => setOnline(false);
    document.addEventListener("visibilitychange", onReturn);
    window.addEventListener("online", readAgain);
    window.addEventListener("offline", lost);
    const timer = setInterval(onReturn, READ_AGAIN_MS);
    return () => {
      document.removeEventListener("visibilitychange", onReturn);
      window.removeEventListener("online", readAgain);
      window.removeEventListener("offline", lost);
      clearInterval(timer);
    };
  }, [readAgain]);

  // No network: read again often, while somebody looks. Only a read that succeeds says it is back: a
  // browser's `online` speaks of the wire, not of the server.
  useEffect(() => {
    if (online) return;
    const timer = setInterval(() => {
      if (document.visibilityState === "visible") readAgain();
    }, READ_AGAIN_OFFLINE_MS);
    return () => clearInterval(timer);
  }, [online, readAgain]);

  // The stream only signals: what changed is read again by the routes. It reconnects on its own.
  const ready = state.kind === "ready";
  useEffect(() => {
    if (!ready || IS_MOCK || typeof EventSource === "undefined") return;
    const stream = new EventSource(appApi.streamUrl(org, app));
    stream.addEventListener("changed", readAgain);
    return () => stream.close();
  }, [ready, org, app, readAgain]);

  const value = useMemo(
    () => ({ org, app, state, tick, online, readAt, report, readAgain, screens }),
    [org, app, state, tick, online, readAt, report, readAgain, screens],
  );
  return <Session.Provider value={value}>{children}</Session.Provider>;
}
