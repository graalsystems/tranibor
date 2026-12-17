// SPDX-License-Identifier: Apache-2.0
"use client";

import {
  Button,
  buttonClasses,
  Code,
  ErrorNote,
  Field,
  Input,
} from "@/components/ui";
import { useSearchParams } from "next/navigation";
import { Suspense, useEffect, useState, useSyncExternalStore } from "react";
import { useHostOrg } from "@/components/served-theme";
import { SignInCard } from "@/components/sign-in-frame";
import { api, ApiError, IS_MOCK } from "@/lib/api";
import { useMessages } from "@/lib/i18n";
import { nextPath } from "@/lib/owner-sign-in";
import { organisationSignIn } from "@/lib/sign-in";
import { rememberOrg, rememberedOrg } from "@/lib/remembered-org";
import {
  ceremonyFailure,
  getAssertion,
  passkeysSupported,
} from "@/lib/passkeys";
import type { AuthMethods } from "@/lib/types";

/**
 * The sign-in page. The front end had none: a visitor who was not signed in saw a raw
 * error on every page. Here, as on the publisher's data console's sign-in (the same flow for a company that runs
 * both): the organisation's identifier, then its identity provider (`organisationSignIn`; the API does the
 * redirect, PKCE and `state` included); a button to the instance's identity provider; and, when the
 * deployment allows it, the development sign-in by e-mail, never in production, the API refuses it by itself.
 * The page is drawn without the console's shell, in the sign-in frame (`SignInFrame`, `app/console-shell.tsx`).
 *
 * A personal installation (ADR 0242 §4) has no identity provider: the page asks `/auth/methods` first, and on
 * the computer's own address (the loopback door) it shows the owner's way in, `tranibor local open`, instead;
 * through the relay, a passkey's sign-in, and how to pair the phone from the computer. A step-up asked through
 * the relay comes here as `?reauth=passkey&next=...`: the passkey re-authenticates the session, and the page
 * goes back to `next`.
 */
export default function LoginPage() {
  return (
    <Suspense>
      <Connexion />
    </Suspense>
  );
}

function Connexion() {
  const params = useSearchParams();
  const { t } = useMessages();
  const devLogin = process.env.NEXT_PUBLIC_DEV_LOGIN === "true";
  // The local install (`compose.yaml`) bakes the demo admin and the demo project in: one click on
  // "enter" and the first sign-in lands on a project with a work item, not on an empty page.
  const next =
    params.get("next") ||
    (devLogin && process.env.NEXT_PUBLIC_DEV_LOGIN_NEXT) ||
    "/";
  const [email, setEmail] = useState(
    devLogin ? (process.env.NEXT_PUBLIC_DEV_LOGIN_EMAIL ?? "") : "",
  );
  // A sign-in link per organisation (`/login?org=acme`) goes to that organisation's own provider.
  // On a host an organisation owns (`agentic.client.com`), the sign-in implies that organisation (ADR 0175).
  const hostOrg = useHostOrg();
  const linkOrg = hostOrg ?? params.get("org") ?? undefined;
  // The field starts on the organisation the page already knows: the host's, the link's, else the one this
  // browser remembers. Read after hydration (`useSyncExternalStore`): the server knows no browser storage.
  const remembered = useSyncExternalStore(
    noSubscription,
    rememberedOrg,
    () => null,
  );
  const [typed, setTyped] = useState<string | null>(null);
  const organization = typed ?? linkOrg ?? remembered ?? "";
  const methods = useAuthMethods(params.get("reauth") === "passkey");
  if (methods?.posture === "personal") {
    return (
      <PersonalSignIn
        methods={methods}
        reauth={params.get("reauth") === "passkey"}
      />
    );
  }

  return (
    <SignInCard
      title={t("shell.login.title")}
      subtitle={t("shell.login.subtitle")}
    >
      {IS_MOCK ? (
        <p className="text-sm text-ink-muted">{t("shell.login.demo")}</p>
      ) : (
        <div className="space-y-3">
          <form
            className="space-y-4 text-sm"
            onSubmit={(event) => {
              event.preventDefault();
              const way = organisationSignIn(next, organization, linkOrg);
              // The organisation the person named is the one to open once signed in, when they belong to it.
              if (way.remember) rememberOrg(way.remember);
              window.location.assign(way.url);
            }}
          >
            <Field
              label={t("shell.login.organization")}
              hint={t("shell.login.organizationHint")}
            >
              {(field) => (
                <Input
                  {...field}
                  name="organization"
                  autoComplete="organization"
                  autoCapitalize="none"
                  spellCheck={false}
                  // On a host an organisation owns, the sign-in is that organisation's (ADR 0175).
                  readOnly={hostOrg !== null}
                  value={organization}
                  onChange={(event) => setTyped(event.target.value)}
                  placeholder={t("shell.login.organizationPlaceholder")}
                  className="h-9 w-full"
                />
              )}
            </Field>
            <button
              type="submit"
              className={buttonClasses("primary", "lg", "w-full")}
            >
              {t("shell.login.continue")}
            </button>
          </form>
          <a
            href={api.loginUrl(next, undefined, false, { org: linkOrg })}
            className={buttonClasses(
              "ghost",
              "sm",
              "w-full text-ink-muted hover:text-ink",
            )}
          >
            {t("shell.login.withIdp")}
          </a>
          <p className="border-t border-line pt-3 text-xs text-ink-muted">
            {t("shell.login.sso")}
          </p>
        </div>
      )}
      {devLogin && !IS_MOCK && (
        <form
          className="space-y-2 border-t border-line pt-4 text-sm"
          onSubmit={(event) => {
            event.preventDefault();
            if (email) window.location.assign(api.loginUrl(next, email));
          }}
        >
          <p className="text-xs text-ink-muted">{t("shell.login.devTitle")}</p>
          <Input
            aria-label={t("shell.login.devEmail")}
            value={email}
            onChange={(event) => setEmail(event.target.value)}
            placeholder="admin@acme.dev"
            className="w-full"
          />
          <button type="submit" className={buttonClasses("secondary", "sm")}>
            {t("shell.login.enter")}
          </button>
        </form>
      )}
    </SignInCard>
  );
}

/** Browser storage sends no event this page needs: the remembered organisation is read once. */
function noSubscription(): () => void {
  return () => undefined;
}

/**
 * What `/auth/methods` says of this door; `null` until it answers, or when it cannot be read. In demo mode only a
 * step-up sent here (`?reauth=passkey`) asks: the demo's sign-in page stays the demo's, and a step-up is shown
 * the relay door it came through.
 */
function useAuthMethods(stepUp: boolean): AuthMethods | null {
  const [methods, setMethods] = useState<AuthMethods | null>(null);
  useEffect(() => {
    if (IS_MOCK && !stepUp) return;
    let current = true;
    api.authMethods().then(
      (answer) => {
        if (current) setMethods(answer);
      },
      () => undefined,
    );
    return () => {
      current = false;
    };
  }, [stepUp]);
  return methods;
}

/** A personal installation's sign-in: no identity provider, no password, one way in per door (ADR 0242 §4). */
function PersonalSignIn({
  methods,
  reauth,
}: {
  methods: AuthMethods;
  reauth: boolean;
}) {
  const owner = methods.methods.includes("owner");
  const passkey =
    methods.door === "relay" && methods.methods.includes("passkey");
  return (
    <SignInCard
      title={passkey && reauth ? "Confirm it is you" : "Sign in"}
      subtitle={
        passkey && reauth
          ? "What you were doing asks for a recent sign-in: confirm with your passkey, then carry on."
          : "This installation is yours alone: there is no password to type."
      }
    >
      {passkey && <PasskeySignIn reauth={reauth} />}
      {owner ? (
        <div className="space-y-2 text-sm">
          <p>
            On this computer, run <Code>tranibor local open</Code>, or open the
            desktop app: it signs you in with this installation&apos;s owner key
            and opens the console.
          </p>
          <p className="text-xs text-ink-muted">
            The link it opens is valid for one minute, once.
          </p>
        </div>
      ) : methods.door === "relay" &&
        methods.methods.includes("device_pairing") ? (
        <div className="space-y-2 text-sm">
          <p>
            {passkey ? "No passkey on this device yet? " : ""}Pair this phone
            from your computer: open the console there, go to My account ›
            Devices, show a pairing code and scan it with this phone&apos;s
            camera.
          </p>
          <p className="text-xs text-ink-muted">
            The code is valid for five minutes, once.
          </p>
        </div>
      ) : methods.door === "relay" ? (
        <p className="text-sm">
          Signing in through the relay is not available yet: open the console on
          the computer the installation runs on.
        </p>
      ) : (
        <p className="text-sm">
          This installation has no owner key yet: run{" "}
          <Code>tranibor local init</Code> on its computer.
        </p>
      )}
    </SignInCard>
  );
}

/**
 * A passkey's sign-in through the relay (ADR 0242 §4): the browser's own dialogue, then the page this one was
 * sent from. With a session already open, the same gesture re-authenticates it.
 */
function PasskeySignIn({ reauth }: { reauth: boolean }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function signIn() {
    setBusy(true);
    setError(null);
    try {
      const options = await api.startPasskeySignIn();
      const credential = await getAssertion(options.public_key);
      await api.signInWithPasskey(credential);
      window.location.assign(nextPath(window.location.search));
    } catch (failure) {
      setError(
        failure instanceof ApiError
          ? failure.message
          : ceremonyFailure(failure),
      );
      setBusy(false);
    }
  }

  if (!passkeysSupported()) {
    return (
      <p className="text-sm">
        This browser cannot use passkeys: open the console in a recent browser.
      </p>
    );
  }
  return (
    <div className="space-y-3 text-sm" data-testid="passkey-sign-in">
      <Button tone="primary" onClick={() => void signIn()} disabled={busy}>
        {reauth ? "Confirm with a passkey" : "Sign in with a passkey"}
      </Button>
      <p className="text-xs text-ink-muted">
        Your device asks for its screen lock: fingerprint, face or PIN.
      </p>
      {error && <ErrorNote>{error}</ErrorNote>}
    </div>
  );
}
