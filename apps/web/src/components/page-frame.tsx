// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery } from "@tanstack/react-query";
import type { ArtifactPageAddress } from "@tranibor/contracts/api";
import { Play, Square } from "lucide-react";
import { useId, useState, type ReactNode } from "react";
import { Button, Empty } from "@/components/ui";
import { api, ApiError } from "@/lib/api";
import { useMessages } from "@/lib/i18n";
import { ALLOW, isRefusal, knownRefusal, type PageType } from "@/lib/pages";
import { useSession } from "@/lib/session";

/** The height of the frame, in pixels. The page says nothing of its own: the console does not listen to it. */
const HEIGHT = { min: 240, max: 1600, step: 40, start: 520 };

/**
 * A page or a diagram a model wrote, run in a frame that reaches nothing (S95-15, ADR 0296 points 4 to 9): the one
 * viewer of the Ask panel, of an artifact's page and of a ticket.
 *
 * - A page runs when the person asks: until then the console says what it is, who produced it and that its content
 *   was generated. A diagram, whose page is the platform's own, is drawn at once.
 * - The address is asked for each time, and each address gets a frame element of its own. Stopping the page, or
 *   leaving it, removes the frame.
 * - NOTHING here reads what the page says: no `message` listener, no height it would ask for. A test refuses one.
 * - What cannot run is shown as its source, under one sentence that says why.
 *
 * The frame holds the platform's shell, whose own frame holds the page (`sandbox="allow-scripts"`, an opaque
 * origin). The shell keeps its origin (`allow-same-origin`): its policy and the page's name it, and it has no script.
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
}) {
  const { t } = useMessages();
  const { orgs } = useSession();
  const after = useId();
  const [height, setHeight] = useState(HEIGHT.start);
  // Each run is a round of its own: another address, another frame. 0 is a page nobody asked to run.
  const [round, setRound] = useState(type === "mermaid" ? 1 : 0);
  const [stopped, setStopped] = useState(false);
  const [closed, setClosed] = useState(0);
  const edition = useQuery({ queryKey: ["edition"], queryFn: () => api.edition(), staleTime: Infinity, retry: false });
  const known = knownRefusal({
    available: edition.data?.pages?.available,
    setting: orgs?.find((each) => each.slug === org)?.artifacts_pages,
    revision,
  });
  const running = round > 0 && !stopped && known === null && closed !== round;
  const address = useQuery({
    queryKey: ["artifact-page-address", ...pageKey, round],
    queryFn: ask,
    enabled: running,
    // An address opens one page for five minutes: never read again, never kept.
    staleTime: Infinity,
    gcTime: 0,
    retry: false,
    refetchOnWindowFocus: false,
    refetchOnReconnect: false,
  });
  const run = () => {
    setStopped(false);
    setRound((n) => n + 1);
  };
  const refused = address.error instanceof ApiError ? address.error.problem.code : undefined;
  const why = known
    ? t(`pages.refused.${known}`)
    : running && address.error
      ? isRefusal(refused)
        ? t(`pages.refused.${refused}`)
        : t("pages.refused.failed", { reason: address.error.message })
      : round > 0 && closed === round && !stopped
        ? t("pages.refused.closed")
        : null;

  if (why !== null) {
    return (
      <div className="space-y-3" data-testid="page-refused">
        <div role="status" className="flex flex-wrap items-center gap-3 rounded border border-line bg-surface-muted p-3 text-sm">
          <p className="min-w-0 flex-1">{why}</p>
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
          {t(type === "html" ? "pages.run" : "pages.draw")}
        </Button>
      </div>
    );
  }
  if (!address.data) return <Empty>{t("pages.opening")}</Empty>;
  return (
    <div className="space-y-2" data-testid="page-running">
      <div className="flex flex-wrap items-center gap-3 text-xs text-ink-muted">
        {/* A page may keep the Tab key for itself: the way past it stands before it. */}
        <a href={`#${after}`} className="sr-only focus:not-sr-only focus:text-accent-strong">
          {t("pages.skip")}
        </a>
        <span className="min-w-0 flex-1">{t("pages.generatedShort")}</span>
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
      {/* A new element for each address: between two rounds nothing is kept, so this one is gone. */}
      <iframe
        src={address.data.url}
        title={t("pages.frame", { name })}
        sandbox="allow-scripts allow-same-origin"
        allow={ALLOW}
        referrerPolicy="no-referrer"
        style={{ height }}
        className="block w-full rounded border border-line bg-white"
        data-testid="page-frame"
        // The shell holds one frame; a refusal, whatever it is, and the browser's own error page hold none.
        onLoad={(event) => {
          if (event.currentTarget.contentWindow?.length === 0) setClosed(round);
        }}
      />
      <div id={after} tabIndex={-1}>
        <Button size="sm" onClick={() => setStopped(true)}>
          <Square size={14} aria-hidden />
          {t(type === "html" ? "pages.stop" : "pages.hide")}
        </Button>
      </div>
    </div>
  );
}
