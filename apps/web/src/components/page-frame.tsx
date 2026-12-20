// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery } from "@tanstack/react-query";
import type { ArtifactPageAddress } from "@tranibor/contracts/api";
import { Play, Square } from "lucide-react";
import Link from "next/link";
import { useId, useRef, useState, type ReactNode } from "react";
import { Button, Empty } from "@/components/ui";
import { api, ApiError } from "@/lib/api";
import { cn } from "@/lib/cn";
import { useMessages } from "@/lib/i18n";
import { useKeptFocus } from "@/lib/kept-focus";
import { isOrgAdminOf } from "@/lib/knowledge";
import { useRecordsChannel } from "@/lib/records-relay";
import { ALLOW, CHOSEN_BY_THE_ORGANISATION, isDrawnByThePlatform, isRefusal, knownRefusal, type PageType } from "@/lib/pages";
import { useSession } from "@/lib/session";

/** The height of the frame, in pixels. The page says nothing of its own: the console does not listen to it. */
const HEIGHT = { min: 240, max: 1600, step: 40, start: 520 };

/** The address, with the console's mode: the frame would follow the system's, which the person may not have chosen
 * here. It is read when the page is opened: a change of mode does not reload a page somebody is using. */
function inTheConsolesMode(address: ArtifactPageAddress): ArtifactPageAddress {
  const mode = document.documentElement.dataset.mode;
  return mode === "light" || mode === "dark" ? { ...address, url: `${address.url}?mode=${mode}` } : address;
}

/**
 * A page or a diagram a model wrote, run in a frame that reaches nothing (S95-15, ADR 0301 points 4 to 9): the one
 * viewer of the Ask panel, of an artifact's page and of a ticket.
 *
 * - A page runs when the person asks: until then the console says what it is, who produced it and that its content
 *   was generated. A diagram and a report, whose page is the platform's own, are drawn at once.
 * - The address is asked for each time, and each address gets a frame element of its own. Stopping the page, or
 *   leaving it, removes the frame.
 * - NOTHING here reads what the page says: no `message` listener, no height it would ask for. A test refuses one.
 *   The one exception is the page's request for a channel to its records, answered once, for the frame made here,
 *   by `lib/records-relay.ts` (S97-09d, ADR 0314 §4); `head` is the artifact whose records it relays, absent for a
 *   work item's output, which reaches none.
 * - The keyboard stays where the person put it: they go in the page by a click on it or with the Tab key, and a page
 *   that takes the focus by itself is stopped (`lib/kept-focus.ts`).
 * - What cannot run is shown as its source, under one sentence that says why, and where the organisation's setting
 *   is the reason, its administrator is told where it is.
 *
 * - A page refused only for its sources opens inert (ADR 0338 §5, `inert` in its address): the console says above it
 *   that its scripts do not run here, and its frame does not allow them.
 *
 * The frame holds the platform's shell, whose own frame holds the page (`sandbox="allow-scripts"`, an opaque
 * origin). The shell keeps its origin (`allow-same-origin`): its policy and the page's name it, and it has no script.
 * An inert page's frame has no `allow-scripts`: the shell needs none, and a frame inside it inherits the restriction,
 * a third wall beside the shell's empty `sandbox` and the page's `script-src 'none'`.
 */
export function PageFrame({
  type,
  name,
  by,
  from,
  org,
  revision,
  pageKey,
  ask,
  source,
  head,
}: {
  type: PageType;
  name: string;
  /** Who produced it, as a sentence. */
  by: string;
  /** What it was made from, where the caller does not show it already. */
  from?: ReactNode;
  /** The organisation whose setting decides, when the caller knows it. */
  org?: string | null;
  /** What a person's version records of where it comes from; absent for a ticket's output. */
  revision?: Parameters<typeof knownRefusal>[0]["revision"];
  /** The version in view, for the cache. */
  pageKey: readonly (string | number)[];
  ask: () => Promise<ArtifactPageAddress>;
  source: ReactNode;
  /** The person's artifact whose records the page may reach (S97-09d); absent for a work item's output. */
  head?: string;
}) {
  const { t } = useMessages();
  const { me, orgs } = useSession();
  const after = useId();
  const frame = useRef<HTMLIFrameElement>(null);
  const cover = useRef<HTMLButtonElement>(null);
  const past = useRef<HTMLDivElement>(null);
  const [height, setHeight] = useState(HEIGHT.start);
  // Each run is a round of its own: another address, another frame. 0 is a page nobody asked to run.
  const [round, setRound] = useState(isDrawnByThePlatform(type) ? 1 : 0);
  const [stopped, setStopped] = useState(false);
  const [closed, setClosed] = useState<{ round: number; why: "closed" | "keyboard" } | null>(null);
  const edition = useQuery({ queryKey: ["edition"], queryFn: () => api.edition(), staleTime: Infinity, retry: false });
  const known = knownRefusal({
    available: edition.data?.pages?.available,
    setting: orgs?.find((each) => each.slug === org)?.artifacts_pages,
    revision,
    type,
  });
  const running = round > 0 && !stopped && known === null && closed?.round !== round;
  const address = useQuery({
    queryKey: ["artifact-page-address", ...pageKey, round],
    queryFn: async () => inTheConsolesMode(await ask()),
    enabled: running,
    // An address opens one page for five minutes: never read again, never kept.
    staleTime: Infinity,
    gcTime: 0,
    retry: false,
    refetchOnWindowFocus: false,
    refetchOnReconnect: false,
  });
  const { inside, enter } = useKeptFocus({
    frame,
    cover,
    after: past,
    running: running && address.data !== undefined,
    onTaken: () => setClosed({ round, why: "keyboard" }),
  });
  const [channelClosed, setChannelClosed] = useState<{ round: number; why: string } | null>(null);
  useRecordsChannel({
    frame,
    address: running ? (address.data?.url ?? null) : null,
    head: head ?? null,
    records: address.data?.records,
    onClosed: (why) => setChannelClosed({ round, why }),
  });
  const run = () => {
    setStopped(false);
    setRound((n) => n + 1);
  };
  const refused = address.error instanceof ApiError ? address.error.problem.code : undefined;
  const code = known ?? (running && isRefusal(refused) ? refused : null);
  const why = code
    ? code === "invalid_report" && address.error instanceof ApiError
      ? t("pages.refused.invalid_report", { reason: address.error.problem.detail ?? address.error.message })
      : t(`pages.refused.${code}`)
    : running && address.error
      ? t("pages.refused.failed", { reason: address.error.message })
      : round > 0 && closed?.round === round && !stopped
        ? t(`pages.refused.${closed.why}`)
        : null;

  if (why !== null) {
    return (
      <div className="space-y-3" data-testid="page-refused">
        <div role="status" className="flex flex-wrap items-center gap-3 rounded border border-line bg-surface-muted p-3 text-sm">
          <p className="min-w-0 flex-1">
            {why}
            {code && CHOSEN_BY_THE_ORGANISATION.has(code) && (
              <>
                {" "}
                {org && isOrgAdminOf(me?.memberships ?? [], org) ? (
                  <Link href="/admin/artifacts#running-pages" className="text-primary-text underline">
                    {t("pages.setting")}
                  </Link>
                ) : (
                  t("pages.settingElsewhere")
                )}
              </>
            )}
          </p>
          {known === null && (
            <Button size="sm" onClick={run}>
              {t("pages.again")}
            </Button>
          )}
        </div>
        {source}
      </div>
    );
  }
  if (round === 0 || stopped) {
    return (
      <div className="space-y-3 rounded border border-line bg-surface-muted p-4 text-sm" data-testid="page-before">
        <p className="font-medium" data-verbatim>
          {name}
        </p>
        <p className="text-ink-muted">{by}</p>
        {from}
        <p className="text-ink-muted">{t("pages.generated")}</p>
        <Button tone="primary" size="sm" onClick={run}>
          <Play size={14} aria-hidden />
          {t(type === "html" ? "pages.run" : type === "report" ? "pages.drawReport" : "pages.draw")}
        </Button>
      </div>
    );
  }
  if (!address.data) return <Empty>{t("pages.opening")}</Empty>;
  return (
    <div className="space-y-2" data-testid="page-running">
      <div className="flex flex-wrap items-center gap-3 text-xs text-ink-muted">
        {/* A page may keep the Tab key for itself: the way past it stands before it. */}
        <a href={`#${after}`} className="sr-only focus:not-sr-only focus:text-primary-text">
          {t("pages.skip")}
        </a>
        <span className="min-w-0 flex-1">{t("pages.generatedShort")}</span>
        {channelClosed?.round === round && (channelClosed.why === "flood" || channelClosed.why === "refused") && (
          <span role="status" className="basis-full text-warn" data-testid="page-records-closed">
            {t(`pages.records.closed.${channelClosed.why}`)}
          </span>
        )}
        {address.data.inert && (
          <span role="status" className="basis-full text-warn" data-testid="page-inert">
            {t("pages.inert")}{" "}
            {org && isOrgAdminOf(me?.memberships ?? [], org) ? (
              <Link href="/admin/artifacts#running-pages" className="text-primary-text underline">
                {t("pages.setting")}
              </Link>
            ) : (
              t("pages.settingElsewhere")
            )}
          </span>
        )}
        {address.data.records?.state === "owner_not_opened" && (
          <span role="status" className="basis-full" data-testid="page-records-waiting">
            {t("pages.records.ownerNotOpened")}
          </span>
        )}
        <label className="inline-flex items-center gap-2">
          {t("pages.height")}
          <input
            type="range"
            min={HEIGHT.min}
            max={HEIGHT.max}
            step={HEIGHT.step}
            value={height}
            onChange={(event) => setHeight(Number(event.target.value))}
          />
        </label>
      </div>
      <div className="relative">
        {/* Over the page until the person goes in it: a page cannot tell the console that they pressed on it. */}
        <button
          ref={cover}
          type="button"
          aria-label={t("pages.use")}
          title={t("pages.use")}
          onClick={enter}
          className={cn("absolute inset-0 z-10 w-full cursor-pointer rounded", inside && "pointer-events-none")}
          data-testid="page-cover"
        />
        {/* A new element for each address: between two rounds nothing is kept, so this one is gone. */}
        <iframe
          ref={frame}
          src={address.data.url}
          title={t("pages.frame", { name })}
          sandbox={address.data.inert ? "allow-same-origin" : "allow-scripts allow-same-origin"}
          allow={ALLOW}
          referrerPolicy="no-referrer"
          style={{ height }}
          className="block w-full rounded border border-line bg-white"
          data-testid="page-frame"
          // The shell holds one frame; a refusal, whatever it is, and the browser's own error page hold none.
          onLoad={(event) => {
            if (event.currentTarget.contentWindow?.length === 0) setClosed({ round, why: "closed" });
          }}
        />
      </div>
      <div id={after} ref={past} tabIndex={-1}>
        <Button size="sm" onClick={() => setStopped(true)}>
          <Square size={14} aria-hidden />
          {t(type === "html" ? "pages.stop" : type === "report" ? "pages.hideReport" : "pages.hide")}
        </Button>
      </div>
    </div>
  );
}
