// SPDX-License-Identifier: Apache-2.0
"use client";

/**
 * A partner's own page of a screen in its frame, and the blocks where it cannot run (S112-41, ADR 0391 points 5
 * and 6). The blocks are drawn when the address is refused (409), when the page did not ask for its channel in eight
 * seconds, when its channel is closed, or when the person asks for the simple view, which is kept for the screen.
 * The page asks; `confirm-sheet.tsx` is where the person decides.
 */
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useRef, useState } from "react";
import { fieldDefaults } from "@/components/apps/fields";
import { canDecide, formOf, type Schema } from "@/components/apps/blocks/decision";
import { ANYWHERE, BUTTONS } from "@/components/apps/blocks/parts";
import { appApi } from "@/lib/apps/api";
import { useAppMessages } from "@/lib/apps/i18n";
import { PageRefusal, realPress, usePageChannel, type PageHost, type Values } from "@/lib/apps/page-relay";
import { appPath, useReadAgain } from "@/lib/apps/session";
import { cn } from "@/lib/cn";
import { useKeptFocus } from "@/lib/kept-focus";
import { ALLOW } from "@/lib/pages";
import { appStoredName } from "@/lib/stored-names";
import { PageConfirmSheet, type Asked, type Ended } from "./confirm-sheet";
import { BlockView, type AppPageProps } from "./registry";

/** How long the page has to ask for its channel before the blocks are drawn. */
export const ASKS_WITHIN_MS = 8000;
/** Refusals and cancels in a row before the shell stops listening. */
const STRIKES = 3;

/** By app: a page cannot start the count again by sending the person to another screen. */
const strikes = new Map<string, number>();
export function forgetStrikes(): void {
  strikes.clear();
}

export function AppPage(props: AppPageProps) {
  // Another version or another screen is another page, another frame and another channel.
  return <Page key={`${props.org}/${props.app.slug}/${props.app.digest}/${props.screen.id}`} {...props} />;
}

/** The page's values are only what the form can draw as they are. */
function fits(form: Schema | null, values: Values): boolean {
  const properties = ((form?.properties ?? {}) as Record<string, Record<string, unknown> | undefined>) || {};
  return Object.entries(values).every(([name, value]) => {
    const field = Object.hasOwn(properties, name) ? properties[name] : undefined;
    if (!field) return false;
    const types = [field.type].flat();
    const branches = (field.oneOf ?? field.anyOf) as { const?: unknown }[] | undefined;
    if (Array.isArray(field.enum)) return field.enum.includes(value);
    if (branches?.some((branch) => branch.const !== undefined)) return branches.some((branch) => branch.const === value);
    if (types.includes("boolean")) return typeof value === "boolean";
    if (types.includes("number") || types.includes("integer")) return typeof value === "number";
    return typeof value === "string";
  });
}

type Pending = { asked: Asked; end: (ended: Ended) => void };

function stored(name: string): boolean {
  try {
    return window.sessionStorage.getItem(name) === "1";
  } catch {
    return false;
  }
}

function Page({ org, app, screen }: AppPageProps) {
  const { t } = useAppMessages();
  const router = useRouter();
  const readAgain = useReadAgain();
  const name = appStoredName(org, app.slug, `simple.${screen.id}`);
  const counted = `${org}/${app.slug}`;
  const [simple, setSimple] = useState(() => stored(name));
  const [address, setAddress] = useState<string | null>(null);
  const [failed, setFailed] = useState<"refused" | "stopped" | null>(null);
  const [asking, setAsking] = useState<Pending | null>(null);
  const [covered, setCovered] = useState(() => (strikes.get(counted) ?? 0) >= STRIKES);
  const [done, setDone] = useState<string | null>(null);
  const frame = useRef<HTMLIFrameElement>(null);
  const nobody = useRef<HTMLElement>(null);
  /** A gesture is being prepared or is on the sheet: read and written in the same tick as the messages. */
  const busy = useRef(false);
  const listening = useRef<ReturnType<typeof setTimeout> | null>(null);
  const framed = !simple && failed === null;

  useEffect(() => {
    if (simple) return;
    let wanted = true;
    appApi.openPage(org, app.slug, screen.id).then(
      (opened) => {
        if (!wanted) return;
        const mode = document.documentElement.dataset.mode === "dark" ? "dark" : "light";
        setAddress(`${opened.url}?mode=${mode}`);
      },
      () => wanted && setFailed("refused"),
    );
    return () => {
      wanted = false;
      setAddress(null);
    };
  }, [org, app.slug, screen.id, simple]);

  useEffect(() => {
    if (address === null) return;
    listening.current = setTimeout(() => setFailed("refused"), ASKS_WITHIN_MS);
    return () => clearTimeout(listening.current!);
  }, [address]);

  const strike = useCallback(() => {
    const count = (strikes.get(counted) ?? 0) + 1;
    strikes.set(counted, count);
    if (count >= STRIKES) setCovered(true);
  }, [counted]);

  /** One gesture at a time, and none while the cover is up. */
  const gesture = async (prepare: () => Promise<Asked>): Promise<unknown> => {
    if ((strikes.get(counted) ?? 0) >= STRIKES) throw new PageRefusal("paused", "the person was asked too many times");
    if (busy.current) {
      strike();
      throw new PageRefusal("busy", "the person is already being asked");
    }
    busy.current = true;
    let asked: Asked;
    try {
      asked = await prepare();
    } catch (error) {
      busy.current = false;
      if (error instanceof PageRefusal) strike();
      throw error;
    }
    setDone(null);
    return new Promise((resolve, reject) => {
      setAsking({
        asked,
        end: (ended) => {
          busy.current = false;
          setAsking(null);
          if (ended.sent) {
            strikes.delete(counted);
            setDone(ended.done);
            resolve(ended.value);
            readAgain();
            relay.current?.changed();
          } else {
            strike();
            reject(ended.refusal);
          }
        },
      });
    });
  };

  const host: PageHost = {
    block: (block, cursor) => appApi.block(org, app.slug, screen.id, block, cursor),
    file: async (item, block, file) => {
      const from = { screen: screen.id, block };
      const bytes = await appApi.itemFile(org, app.slug, item, file, from);
      return new Blob([bytes], { type: /^(image\/(jpeg|png|gif|webp|heic)|application\/pdf)$/.test(bytes.type) ? bytes.type : "application/octet-stream" });
    },
    decide: (block, item, choiceId, values) =>
      gesture(async () => {
        const card = await appApi.item(org, app.slug, item, { screen: screen.id, block });
        const choice = canDecide(card) ? card.choices?.find((each) => each.id === choiceId) : undefined;
        if (!choice) throw new PageRefusal("not_offered", t("appsPage.notOffered"));
        if (!fits(formOf(choice), values)) throw new PageRefusal("invalid", t("appsBlocks.invalid"));
        return { kind: "decide", block, card, choice, values };
      }),
    start: (block, values) =>
      gesture(async () => {
        const read = await appApi.block(org, app.slug, screen.id, block);
        const start = read.type === "start" && !read.unavailable ? read.start : undefined;
        if (!start) throw new PageRefusal("not_offered", t("appsPage.notOffered"));
        if (!fits(start.form, values)) throw new PageRefusal("invalid", t("appsBlocks.invalid"));
        return { kind: "start", block, start, values: { ...fieldDefaults(start.form), ...values } };
      }),
    open: (to) => {
      if (busy.current || (strikes.get(counted) ?? 0) >= STRIKES) throw new PageRefusal("busy", "the person is being asked");
      router.push(appPath(org, app.slug, `s/${encodeURIComponent(to)}`));
    },
  };

  const relay = usePageChannel({
    frame,
    address: framed ? address : null,
    hello: {
      language: app.language,
      mode: address?.endsWith("dark") ? "dark" : "light",
      colour: app.look?.colour ?? null,
      screen: screen.id,
      features: app.features,
      currency: app.currency,
      time_zone: app.time_zone,
    },
    blocks: screen.blocks.map((block) => block.id),
    screens: app.screens.map((each) => each.id),
    host,
    onAsked: () => clearTimeout(listening.current!),
    onClosed: () => setFailed("stopped"),
  });

  // What the shell reads again, the page is told of.
  const readAt = useRef(screen.read_at);
  useEffect(() => {
    if (readAt.current === screen.read_at) return;
    readAt.current = screen.read_at;
    relay.current?.changed();
  }, [screen.read_at, relay]);

  // While the person is asked, a page that takes the keyboard gives it back.
  useKeptFocus({ frame, cover: nobody, after: nobody, running: framed && asking !== null, onTaken: () => setCovered(true) });

  const keep = (next: boolean) => {
    try {
      window.sessionStorage.setItem(name, next ? "1" : "0");
    } catch {
      // Kept for as long as the screen is open, then.
    }
    setFailed(null);
    setAsking(null);
    busy.current = false;
    setSimple(next);
  };

  if (!framed) {
    return (
      <>
        {failed === "stopped" && (
          <p role="status" className="text-sm text-ink-muted">
            {t("appsPage.stopped")}
          </p>
        )}
        {simple && (
          <button type="button" className={cn(BUTTONS.quiet, "self-end")} onClick={() => keep(false)}>
            {t("appsPage.showPage")}
          </button>
        )}
        {screen.blocks.map((block) => (
          <BlockView key={block.id} org={org} app={app} screen={screen.id} block={block} />
        ))}
      </>
    );
  }
  return (
    <>
      <button type="button" className={cn(BUTTONS.quiet, "self-end")} onClick={() => keep(true)}>
        {t("appsPage.simple")}
      </button>
      <p role="status" className={cn("text-base font-medium", ANYWHERE, !done && "sr-only")}>
        <bdi>{done}</bdi>
      </p>
      {address === null ? (
        <p className="text-ink-muted">{t("appsShell.loading")}</p>
      ) : (
        <div className="relative">
          <iframe
            ref={frame}
            src={address}
            title={t("appsPage.frame", { title: screen.title, partner: app.partner })}
            sandbox="allow-scripts allow-same-origin"
            allow={ALLOW}
            referrerPolicy="no-referrer"
            inert={asking !== null || covered}
            data-testid="app-page-frame"
            className="block h-[70dvh] w-full rounded border border-line"
            // The shell holds one frame; a refusal and the browser's own error page hold none.
            onLoad={(event) => {
              if (event.currentTarget.contentWindow?.length === 0) setFailed("refused");
            }}
          />
          {covered && (
            <div className="absolute inset-0 flex flex-col items-center justify-center gap-3 rounded border border-line-strong bg-raised p-4 text-center">
              <p className="text-base font-medium">{t("appsPage.keepsAsking")}</p>
              <button
                type="button"
                className={BUTTONS.primary}
                onClick={(event) => {
                  if (!realPress(event)) return;
                  strikes.delete(counted);
                  setCovered(false);
                }}
              >
                {t("appsPage.continue")}
              </button>
            </div>
          )}
        </div>
      )}
      {asking && <PageConfirmSheet org={org} app={app} screen={screen.id} asked={asking.asked} onEnd={asking.end} />}
    </>
  );
}
