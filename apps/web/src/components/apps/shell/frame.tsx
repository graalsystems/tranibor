// SPDX-License-Identifier: Apache-2.0
"use client";

/**
 * The frame of an app (S112-30): a top bar with the logo, the customer's name and the account, the screen,
 * and tabs at the bottom under 768 px, on the left above. No word of the console.
 */
import type { ReactNode } from "react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import {
  Calendar,
  Camera,
  ChartColumn,
  Check,
  Circle,
  CircleHelp,
  CircleUserRound,
  Euro,
  File,
  House,
  Inbox,
  List,
  MessageCircle,
  Mic,
  Phone,
  Send,
  Settings,
  Sun,
  Users,
  type LucideIcon,
} from "lucide-react";
import type { MyApp } from "@tranibor/contracts/api";
import { AppMessagesProvider, useAppMessages, type AppLanguage } from "@/lib/apps/i18n";
import { AppSessionProvider, appPath, useAppSession } from "@/lib/apps/session";
import { cn } from "@/lib/cn";
import { usePublicApp } from "./door";
import { InstallHint } from "./install-hint";
import { useLook } from "./look";
import { Logo, Page, TITLE, TOUCH_BUTTON, Words } from "./parts";

/** The icons an app may name (`app.schema.json`). */
const ICONS: Record<string, LucideIcon> = {
  home: House,
  sun: Sun,
  inbox: Inbox,
  send: Send,
  check: Check,
  list: List,
  calendar: Calendar,
  file: File,
  euro: Euro,
  phone: Phone,
  message: MessageCircle,
  mic: Mic,
  camera: Camera,
  users: Users,
  chart: ChartColumn,
  help: CircleHelp,
  settings: Settings,
};

/** A page of an app that needs a session: everything but joining and signing in. */
export function SignedApp({ org, app, children }: { org: string; app: string; children: ReactNode }) {
  return (
    <AppSessionProvider org={org} app={app}>
      <Gate>{children}</Gate>
    </AppSessionProvider>
  );
}

function Gate({ children }: { children: ReactNode }) {
  const { state } = useAppSession();
  if (state.kind === "ready") return <Ready me={state.me}>{children}</Ready>;
  if (state.kind === "loading") return <Page>{null}</Page>;
  // The partner's name and nothing else: a suspended app says no more.
  if (state.kind === "suspended")
    return (
      <Page>
        <h1 className={cn(TITLE, "text-center")}>
          <Words>{state.partner}</Words>
        </h1>
      </Page>
    );
  return <Refused />;
}

/** What is said when the app could not be read: in the app's language, asked of its public route. */
function Refused() {
  const { org, app, state, readAgain } = useAppSession();
  const { found } = usePublicApp(org, app);
  const read = found && "app" in found ? found.app : null;
  useLook(read?.look?.colour, read?.language);
  if (!found) return <Page>{null}</Page>;
  return (
    <AppMessagesProvider language={read?.language ?? "en"}>
      <Said notOpen={state.kind === "notOpen"} noNetwork={state.kind === "failed" && state.noNetwork} retry={readAgain} />
    </AppMessagesProvider>
  );
}

function Said({ notOpen, noNetwork, retry }: { notOpen: boolean; noNetwork: boolean; retry: () => void }) {
  const { t } = useAppMessages();
  const { org, app } = useAppSession();
  return (
    <Page>
      <h1 className={TITLE}>
        {t(notOpen ? "appsShell.notOpen" : noNetwork ? "appsShell.noNetworkYet" : "appsShell.failed")}
      </h1>
      {notOpen ? (
        <Link href={appPath(org, app, "sign-in")} className={TOUCH_BUTTON()}>
          {t("appsShell.otherAddress")}
        </Link>
      ) : (
        <button type="button" className={TOUCH_BUTTON()} onClick={retry}>
          {t("appsShell.retry")}
        </button>
      )}
    </Page>
  );
}

function Ready({ me, children }: { me: MyApp; children: ReactNode }) {
  useLook(me.look?.colour, me.language);
  return (
    <AppMessagesProvider language={me.language as AppLanguage}>
      <Frame me={me}>{children}</Frame>
    </AppMessagesProvider>
  );
}

function Frame({ me, children }: { me: MyApp; children: ReactNode }) {
  const { t, locale } = useAppMessages();
  const { org, app, online, readAt } = useAppSession();
  const pathname = usePathname();
  const tabs = me.screens.filter((screen) => screen.tab);
  const first = tabs[0] ?? me.screens[0];
  const here = (id: string) =>
    pathname === appPath(org, app, `s/${encodeURIComponent(id)}`) || (pathname === appPath(org, app) && first?.id === id);
  const time = readAt?.toLocaleTimeString(locale, { hour: "2-digit", minute: "2-digit", timeZone: me.time_zone });

  return (
    <div className="flex min-h-dvh flex-col text-base">
      <header className="sticky top-0 z-10 flex items-center gap-3 border-b border-line bg-surface px-4 pt-[env(safe-area-inset-top)]">
        <Logo src={me.look?.logo} />
        {/* The padding is outside the two lines: inside, the start of a third would show in it. */}
        <div className="min-w-0 flex-1 py-2">
          <p className="line-clamp-2 font-semibold text-ink [overflow-wrap:anywhere]">
            <bdi>{me.customer}</bdi>
          </p>
        </div>
        <Link
          href={appPath(org, app, "account")}
          aria-label={t("appsShell.account")}
          aria-current={pathname === appPath(org, app, "account") ? "page" : undefined}
          className="flex size-11 shrink-0 items-center justify-center text-ink-muted aria-[current=page]:text-ink"
        >
          <CircleUserRound aria-hidden className="size-6" />
        </Link>
        {!online && (
          <p role="status" className="sr-only">
            {t("appsShell.noNetwork", { time: time ?? "–" })}
          </p>
        )}
      </header>
      {!online && (
        <p aria-hidden className="bg-surface-sunken px-4 py-2 text-sm text-ink">
          {t("appsShell.noNetwork", { time: time ?? "–" })}
        </p>
      )}
      <div className="flex flex-1 flex-col md:flex-row">
        {tabs.length > 0 && (
          <nav
            aria-label={t("appsShell.tabs")}
            className="sticky bottom-0 z-10 order-last border-t border-line bg-surface pb-[env(safe-area-inset-bottom)] md:static md:order-none md:w-52 md:shrink-0 md:border-t-0 md:border-r md:pb-0"
          >
            <ul className="flex md:flex-col md:gap-1 md:p-2">
              {tabs.map((screen) => {
                const Icon = ICONS[screen.icon ?? ""] ?? Circle;
                return (
                  <li key={screen.id} className="min-w-0 flex-1 md:flex-none">
                    <Link
                      href={appPath(org, app, `s/${encodeURIComponent(screen.id)}`)}
                      aria-current={here(screen.id) ? "page" : undefined}
                      className="group flex min-h-14 flex-col items-center justify-center gap-0.5 px-1 py-1 text-ink-muted no-underline aria-[current=page]:font-semibold aria-[current=page]:text-ink md:min-h-11 md:flex-row md:justify-start md:gap-3 md:px-2"
                    >
                      {/* The accent is a ground with its own text, never a text: whatever colour a partner chose. */}
                      <span className="relative flex h-7 w-12 shrink-0 items-center justify-center rounded-pill group-aria-[current=page]:bg-primary group-aria-[current=page]:text-primary-foreground">
                        <Icon aria-hidden className="size-5" />
                        {screen.waiting > 0 && (
                          <span
                            aria-hidden
                            className="absolute -top-1 right-0 min-w-5 rounded-pill bg-ink px-1 text-center text-xs leading-5 font-semibold text-surface"
                          >
                            {screen.waiting}
                          </span>
                        )}
                      </span>
                      <span className="max-w-full truncate text-[length:min(0.75rem,4vw)] md:text-sm md:whitespace-normal md:[overflow-wrap:anywhere]">
                        <bdi>{screen.title}</bdi>
                      </span>
                      {screen.waiting > 0 && (
                        <span className="sr-only">{t("appsShell.waiting", { count: screen.waiting })}</span>
                      )}
                    </Link>
                  </li>
                );
              })}
            </ul>
          </nav>
        )}
        <main id="content" className="min-w-0 flex-1 p-4">
          <div className="mx-auto flex w-full max-w-2xl flex-col gap-4">
            <InstallHint />
            {/* With no network, what was read stays usable: a gesture that does not leave says so itself. */}
            {children}
          </div>
        </main>
      </div>
    </div>
  );
}
