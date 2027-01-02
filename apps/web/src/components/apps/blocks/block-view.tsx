// SPDX-License-Identifier: Apache-2.0
"use client";

/** S112-31: one component per block type, chosen by `block.type`, from the screen's DTO alone. */
import Link from "next/link";
import { useId, type ReactNode } from "react";
import { useAppMessages, type AppMessageKey } from "@/lib/apps/i18n";
import { cn } from "@/lib/cn";
import { ConversationBlock, StartBlock, type AppBlockProps } from "../registry";
import { CardList } from "./card-list";
import { valueText } from "./format";
import { ANYWHERE, LINK } from "./parts";
import { AppText } from "./text-block";

const UNAVAILABLE: Record<string, AppMessageKey> = {
  feature_off: "appsBlocks.unavailable.feature_off",
  workflow_missing: "appsBlocks.unavailable.workflow_missing",
  assistant_missing: "appsBlocks.unavailable.assistant_missing",
};

function Framed({ org, app, block, children }: AppBlockProps & { children: ReactNode }) {
  const id = useId();
  return (
    <section
      aria-labelledby={block.title ? id : undefined}
      className="flex min-w-0 flex-col gap-3"
    >
      {block.title && (
        <h2 id={id} className={cn("text-lg font-semibold text-ink", ANYWHERE)}>
          <bdi>{block.title}</bdi>
        </h2>
      )}
      {block.help && (
        <p className={cn("text-sm text-ink-muted", ANYWHERE)}>
          <bdi>{block.help}</bdi>
        </p>
      )}
      {children}
      {block.opens && (
        <Link
          href={`/a/${encodeURIComponent(org)}/${encodeURIComponent(app.slug)}/s/${encodeURIComponent(block.opens)}`}
          className={cn(LINK, "self-start")}
        >
          <bdi>{app.screens.find((s) => s.id === block.opens)?.title ?? block.title}</bdi>
          <span aria-hidden>&nbsp;→</span>
        </Link>
      )}
    </section>
  );
}

export function BlockView(props: AppBlockProps) {
  const { block, app } = props;
  const { t } = useAppMessages();
  if (block.unavailable)
    return (
      <Framed {...props} block={{ ...block, opens: null }}>
        <p className="text-base text-ink-muted">
          {t(UNAVAILABLE[block.unavailable] ?? "appsBlocks.unavailable.other")}
        </p>
      </Framed>
    );
  switch (block.type) {
    case "text":
      return (
        <Framed {...props}>
          <AppText text={block.text ?? ""} />
        </Framed>
      );
    case "total": {
      const value = valueText(block.value, app);
      return (
        <Framed {...props}>
          <p className={cn("text-[length:min(2.25rem,12vw)] leading-tight font-semibold text-ink", ANYWHERE)}>
            <bdi>{block.partial ? t("appsBlocks.atLeast", { value }) : value}</bdi>
          </p>
        </Framed>
      );
    }
    case "list":
    case "decisions":
    case "agenda":
      return (
        <Framed {...props}>
          {/* A screen or a block of another name starts afresh. */}
          <CardList key={`${props.screen}/${block.id}`} {...props} />
        </Framed>
      );
    case "start":
      return <StartBlock {...props} />;
    case "conversation":
      return <ConversationBlock {...props} />;
    default:
      // A phone can be older than the server.
      return null;
  }
}
