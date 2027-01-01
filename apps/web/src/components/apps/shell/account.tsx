// SPDX-License-Identifier: Apache-2.0
"use client";

/**
 * The account screen (S112-30): address, role, where one is signed in, notifications, who can see one's
 * data (the partner's people, and the others of the app, since when), who took a copy of it, how to get a copy of it, the phone
 * application's entry, and sign out.
 */
import { useCallback, useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import type { MyApp, MyAppAccount } from "@tranibor/contracts/api";
import { Attribution } from "@/components/apps/account/attribution";
import { Questions } from "@/components/apps/account/questions";
import { PhoneSettings } from "@/components/apps/registry";
import { ApiError } from "@/lib/api";
import { appApi } from "@/lib/apps/api";
import { useAppMessages } from "@/lib/apps/i18n";
import { phone } from "@/lib/apps/native";
import { notifyState, turnOff, turnOn, type NotifyState } from "@/lib/apps/push";
import { appPath, useAppSession } from "@/lib/apps/session";
import { appStoredPrefix } from "@/lib/stored-names";
import { TITLE, TOUCH_BUTTON, Words } from "./parts";

/** The roles of the contract, in the reader's words; another one is shown as it is. */
const ROLES = { owner: "appsShell.roles.owner", editor: "appsShell.roles.editor", viewer: "appsShell.roles.viewer" } as const;

const CARD = "raised flex min-w-0 flex-col gap-2 rounded-md border border-line p-4";

/** Everything this app kept in this browser, and nothing of another's. */
function forget(org: string, app: string) {
  const prefix = appStoredPrefix(org, app);
  for (const store of [window.localStorage, window.sessionStorage])
    for (const name of Object.keys(store)) if (name.startsWith(prefix)) store.removeItem(name);
}

export function Account() {
  const { state } = useAppSession();
  return state.kind === "ready" ? <Mine me={state.me} /> : null;
}

function Mine({ me }: { me: MyApp }) {
  const { org, app, tick, report, readAgain } = useAppSession();
  const { t, locale } = useAppMessages();
  const router = useRouter();
  // Null while it is read, and where the route is not served yet (S112-45): the rest still works.
  const [account, setAccount] = useState<MyAppAccount | null>(null);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    let wanted = true;
    appApi.account(org, app).then(
      (read) => wanted && setAccount(read),
      (error: unknown) => {
        if (!wanted) return;
        report(error);
        if (error instanceof ApiError && error.status === 404) setAccount(null);
      },
    );
    return () => {
      wanted = false;
    };
  }, [org, app, tick, report]);

  const day = (at: string) =>
    new Date(at).toLocaleDateString(locale, { dateStyle: "medium", timeZone: me.time_zone });

  const leave = () => {
    forget(org, app);
    router.replace(appPath(org, app, "sign-in"));
  };
  const attempt = async (gesture: () => Promise<unknown>) => {
    setFailed(false);
    try {
      await gesture();
      return true;
    } catch (error) {
      // A session already over is what a sign out wants.
      if (error instanceof ApiError && error.status === 401) leave();
      else {
        report(error);
        setFailed(true);
      }
      return false;
    }
  };
  const signOut = async () => {
    // The notifications first, while there is a session to say so; a refusal there holds nobody in.
    await turnOff(org, app, null).catch(() => undefined);
    if (await attempt(() => appApi.signOut(org, app))) leave();
  };

  return (
    <>
      <title>{`${t("appsShell.account")} · ${me.name}`}</title>
      <h1 className={TITLE}>{t("appsShell.account")}</h1>
      <Questions />
      <dl className={CARD}>
        {account && (
          <>
            <dt className="text-sm text-ink-muted">{t("appsShell.address")}</dt>
            <dd className="min-w-0">
              <Words>{account.email}</Words>
            </dd>
          </>
        )}
        <dt className="text-sm text-ink-muted">{t("appsShell.role")}</dt>
        <dd className="min-w-0">
          <Words>{me.role in ROLES ? t(ROLES[me.role as keyof typeof ROLES]) : me.role}</Words>
        </dd>
      </dl>

      {account && (
        <section className={CARD}>
          <h2 className="text-lg text-ink">{t("appsShell.sessions")}</h2>
          <ul className="flex flex-col divide-y divide-line">
            {account.sessions.map((session) => {
              const name = session.name || t("appsShell.unnamed");
              return (
                <li key={session.id} className="flex flex-wrap items-center gap-3 py-2">
                  <p className="min-w-0 flex-1 basis-40">
                    <Words>{name}</Words>
                    {/* On a line of its own rather than cut at its hyphen. */}
                    {session.current && (
                      <>
                        {" "}
                        <span className="whitespace-nowrap">({t("appsShell.thisSession")})</span>
                      </>
                    )}
                    <span className="block text-sm text-ink-muted">
                      {t("appsShell.since", { date: day(session.opened_at) })}
                    </span>
                  </p>
                  <button
                    type="button"
                    className={TOUCH_BUTTON("secondary")}
                    aria-label={t("appsShell.endNamed", { name })}
                    onClick={async () => {
                      if (!(await attempt(() => appApi.endSession(org, app, session.id)))) return;
                      if (session.current) leave();
                      else readAgain();
                    }}
                  >
                    {t("appsShell.end")}
                  </button>
                </li>
              );
            })}
          </ul>
        </section>
      )}

      {/* Inside the phone application, its own entry says it: a web view has no web push. */}
      {!phone() && <Notifications />}
      <PhoneSettings org={org} app={me} />

      {account && (
        <section className={CARD}>
          <h2 className="text-lg text-ink">{t("appsShell.whoSees")}</h2>
          <p>
            <Words>{t("appsShell.whoSeesText", { partner: account.partner.name })}</Words>
          </p>
          <ul className="list-disc pl-5">
            {account.partner.people.map((person, index) => (
              <li key={index}>
                <Words>{person || t("appsShell.noName")}</Words>
              </li>
            ))}
          </ul>
          {account.others.length > 0 && (
            <>
              <h3 className="text-ink">{t("appsShell.others")}</h3>
              <ul className="list-disc pl-5">
                {account.others.map((other, index) => (
                  <li key={index}>
                    <Words>
                      {[
                        other.name || t("appsShell.noName"),
                        other.role in ROLES ? t(ROLES[other.role as keyof typeof ROLES]) : other.role,
                        t("appsShell.since", { date: day(other.since) }),
                        other.until ? t("appsShell.until", { date: day(other.until) }) : null,
                      ]
                        .filter(Boolean)
                        .join(", ")}
                    </Words>
                  </li>
                ))}
              </ul>
            </>
          )}
          {account.copies.length > 0 && (
            <>
              <h3 className="text-ink">{t("appsShell.copies")}</h3>
              <ul className="list-disc pl-5">
                {account.copies.map((copy, index) => (
                  <li key={index}>
                    <Words>{`${copy.name || t("appsShell.noName")}, ${day(copy.at)}`}</Words>
                  </li>
                ))}
              </ul>
            </>
          )}
          <p>
            <Words>{t("appsShell.askCopy", { partner: account.partner.name })}</Words>
          </p>
        </section>
      )}

      {failed && (
        <p role="alert" className="text-danger-text">
          {t("appsShell.failed")}
        </p>
      )}
      <button type="button" className={TOUCH_BUTTON("danger")} onClick={() => void signOut()}>
        {t("appsShell.signOut")}
      </button>
      <Attribution line={account?.attribution} />
    </>
  );
}

function Notifications() {
  const { org, app, report } = useAppSession();
  const { t } = useAppMessages();
  const [state, setState] = useState<NotifyState | null>(null);
  const [busy, setBusy] = useState(false);
  const look = useCallback(
    () => notifyState(org, app).then(setState, (error: unknown) => (report(error), setState({ kind: "none" }))),
    [org, app, report],
  );
  useEffect(() => void look(), [look]);
  if (!state) return null;

  const press = async (gesture: () => Promise<void>) => {
    setBusy(true);
    await gesture().catch(report);
    await look();
    setBusy(false);
  };
  return (
    <section className={CARD}>
      <h2 className="text-lg text-ink">{t("appsShell.notifications")}</h2>
      <p>
        {t(
          state.kind === "on"
            ? "appsShell.notifyIsOn"
            : state.kind === "off"
              ? "appsShell.notifyIsOff"
              : state.kind === "denied"
                ? "appsShell.notifyDenied"
                : state.kind === "home-screen"
                  ? "appsShell.notifyHomeScreen"
                  : "appsShell.notifyNone",
        )}
      </p>
      {(state.kind === "on" || state.kind === "off") && (
        <button
          type="button"
          disabled={busy}
          className={TOUCH_BUTTON("secondary")}
          onClick={() =>
            void press(() => (state.kind === "on" ? turnOff(org, app, state.id) : turnOn(org, app, state.key)))
          }
        >
          {t(state.kind === "on" ? "appsShell.notifyOff" : "appsShell.notifyOn")}
        </button>
      )}
    </section>
  );
}
