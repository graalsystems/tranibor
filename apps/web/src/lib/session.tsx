// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { usePathname } from "next/navigation";
import { createContext, useContext, useState, type ReactNode } from "react";
import {
  api,
  ApiError,
  DEFAULT_ORG,
  holdOrganisation,
  IS_MOCK,
  isSignInPage,
  orgSlug,
  releaseOrganisation,
  setCurrentOrg,
} from "./api";
import { setOrganisationLocale } from "./i18n";
import {
  ORG_STORAGE_KEY,
  pickOrg,
  rememberOrgCookie,
  rememberedOrg,
} from "./remembered-org";
import type { MeDto, Org } from "./types";
import { forgetUnsent } from "./unsent";

type Session = {
  me: MeDto | null;
  /**
   * The first page of the person's organisations, plus the current and the remembered one even when
   * they are further down: whoever looks up the current organisation here always finds it.
   */
  orgs: Org[];
  /** More organisations than `orgs` holds: the switcher searches the server, it never filters `orgs`. */
  moreOrgs: boolean;
  org: string;
  selectOrg: (slug: string) => void;
  chargement: boolean;
  deconnecter: () => Promise<void>;
};

const SessionContext = createContext<Session | null>(null);
const ORG_KEY = ORG_STORAGE_KEY;
const ORG_PAGE = 50;

/**
 * One page of organisations, then, by the server's exact `slug` filter, the ones the session needs
 * that the page left out (the remembered choice, the current organisation): nothing is searched in
 * the browser over a partial list (ADR 0206).
 */
async function loadOrgs(): Promise<{ orgs: Org[]; more: boolean }> {
  const first = await api.orgs({ limit: ORG_PAGE });
  const orgs = [...first.items];
  if (first.meta.has_more) {
    for (const wanted of new Set([rememberedOrg(), orgSlug()])) {
      if (
        !wanted ||
        orgs.some((o) => o.slug === wanted || o.aliases?.includes(wanted))
      )
        continue;
      orgs.push(
        ...(await api.orgs({ slug: wanted })).items.filter(
          (o) => !orgs.some((k) => k.slug === o.slug),
        ),
      );
    }
  }
  return { orgs, more: first.meta.has_more };
}

/**
 * The session and the current organisation, for the whole front end.
 *
 * Before: no page knew who was signed in (`/me` was only called on the administration), a 401
 * rendered as a raw error message, and the organisation was hard-coded. Here: `/me` once, the
 * person's organisations, a choice remembered in the browser, and the API client that follows it.
 */
export function SessionProvider({ children }: { children: ReactNode }) {
  const queryClient = useQueryClient();
  const pathname = usePathname();
  const me = useQuery({
    queryKey: ["me"],
    queryFn: () => api.me(),
    retry: false,
  });
  const [org, setOrg] = useState<string>(DEFAULT_ORG);
  // The pages' requests wait for the organisation while it is read (#2395); the pages still render.
  useState(() => {
    if (typeof window !== "undefined") holdOrganisation();
    return null;
  });
  const orgs = useQuery({
    queryKey: ["orgs"],
    queryFn: loadOrgs,
    enabled: !!me.data,
    retry: false,
  });
  // The chosen organisation is picked when the list arrives, adjusted during the render and not in
  // an effect (the pattern React documents for "state that depends on a prop"): an effect would set
  // the state after the fact and cause a cascading render.
  const [vues, setVues] = useState<Org[] | null>(null);
  if (orgs.data && orgs.data.orgs !== vues) {
    setVues(orgs.data.orgs);
    let voulue: string | null = null;
    try {
      voulue = window.localStorage.getItem(ORG_KEY);
    } catch {
      voulue = null;
    }
    const choisie = pickOrg(orgs.data.orgs, voulue) ?? DEFAULT_ORG;
    setOrg(choisie);
    setCurrentOrg(choisie);
    // The organisation's language, for a person who chose none (ADR 0241).
    setOrganisationLocale(
      orgs.data.orgs.find((o) => o.slug === choisie)?.language,
    );
    rememberOrgCookie(choisie);
  }

  // No organisation to wait for: nobody is signed in, or the organisations cannot be read. What waits
  // goes with the default, as before; a person signed out has no organisation to read at all.
  if (me.isError || orgs.isError)
    releaseOrganisation({
      signedOut: me.error instanceof ApiError && me.error.status === 401,
    });

  function chooseOrg(slug: string) {
    setOrg(slug);
    setCurrentOrg(slug);
    setOrganisationLocale(
      (orgs.data?.orgs ?? []).find((o) => o.slug === slug)?.language,
    );
    rememberOrgCookie(slug);
    try {
      window.localStorage.setItem(ORG_KEY, slug);
    } catch {
      /* private browsing: the choice does not survive, and that is all */
    }
    void queryClient.invalidateQueries();
  }

  async function deconnecter() {
    if (!IS_MOCK) await api.logout();
    queryClient.clear();
    forgetUnsent();
    window.location.assign(
      new URL("/login", window.location.origin).toString(),
    );
  }

  // Without a session, `request()` has already redirected to /login; nothing else is rendered
  // meanwhile. The sign-in pages themselves, of course, do render (`/login`, and `/auth/owner` where the
  // owner key signs in, ADR 0242 §4), and so does the embedded component (`/embed/`, S63-12): framed, it is
  // never redirected and asks the person to sign in itself.
  const nonConnecte =
    me.error instanceof ApiError &&
    me.error.status === 401 &&
    !isSignInPage(pathname) &&
    !pathname.startsWith("/embed/");
  return (
    <SessionContext.Provider
      value={{
        me: me.data ?? null,
        orgs: orgs.data?.orgs ?? [],
        moreOrgs: orgs.data?.more ?? false,
        org,
        selectOrg: chooseOrg,
        chargement: me.isLoading || (!!me.data && orgs.isLoading),
        deconnecter,
      }}
    >
      {nonConnecte ? null : children}
    </SessionContext.Provider>
  );
}

export function useSession(): Session {
  const session = useContext(SessionContext);
  if (!session) throw new Error("useSession outside SessionProvider");
  return session;
}
