// SPDX-License-Identifier: Apache-2.0
"use client";

import { AtSign, Paperclip, Plug, Plus } from "lucide-react";
import { useState } from "react";
import { Popover } from "@/components/popover";
import type { ConversationSource } from "@/lib/assistants-api";
import { cn } from "@/lib/cn";
import { useMessages } from "@/lib/i18n";
import { useSession } from "@/lib/session";
import { MenuList, type MenuEntry } from "./menu-list";
import { needsConnection, SourcesList, useConversationSources } from "./sources-chip";

/** Whose sources the menu lists: a discussion's, or with none the organisation's (a box not opened yet). */
export interface SourcesOf {
  conversation?: string | null;
  /** Where a connection started from the list brings the person back to. */
  returnTo?: string | null;
  disabled?: boolean;
}

interface PlusProps {
  onFiles?: () => void;
  /** Present: the box can name an object (ADR 0361 §4). */
  onMention?: () => void;
  research?: { on: boolean; onChange: (on: boolean) => void };
  disabled: boolean;
  /** The trigger's size under a finger, as the Send button's. */
  target: string;
}

/**
 * What a message can be given, behind one + (S63-173, ADR 0361): files, an object, the sources Ask reads and the
 * Research switch. A source that needs a connection puts a dot on the button, said in its name. Nothing to offer,
 * no button.
 */
export function PlusMenu({ sources, ...props }: PlusProps & { sources?: SourcesOf }) {
  return sources ? <WithSources of={sources} {...props} /> : <Menu items={[]} {...props} />;
}

function WithSources({ of, ...props }: PlusProps & { of: SourcesOf }) {
  const { org } = useSession();
  // A read that fails leaves the entry out rather than showing an error where nothing was asked.
  const sources = useConversationSources({ conversation: of.conversation, org });
  return <Menu {...props} items={sources.isError ? [] : (sources.data?.items ?? [])} of={of} />;
}

function Menu({ items, of, onFiles, onMention, research, disabled, target }: PlusProps & { items: ConversationSource[]; of?: SourcesOf }) {
  const { t } = useMessages();
  const [listing, setListing] = useState(false);
  if (!onFiles && !onMention && !research && items.length === 0) return null;
  const missing = items.filter(needsConnection).length;
  const label = missing > 0 ? t("ask.plusWarn", { missing }) : t("ask.plus");

  function entries(close: () => void): MenuEntry[] {
    const list: MenuEntry[] = [];
    if (onFiles) {
      list.push({
        key: "files",
        label: t("ask.attach"),
        hint: t("ask.attachHint"),
        icon: Paperclip,
        onSelect: () => {
          close();
          onFiles();
        },
      });
    }
    if (onMention) {
      list.push({
        key: "mention",
        label: t("ask.plusMention"),
        icon: AtSign,
        // After the menu has given the focus back to its button: the box takes it.
        onSelect: () => {
          close();
          requestAnimationFrame(onMention);
        },
      });
    }
    if (items.length > 0) {
      list.push({
        key: "sources",
        label: missing > 0 ? t("ask.sourcesChipWarn", { n: items.length, missing }) : t("ask.sourcesChip", { n: items.length }),
        icon: Plug,
        disabled: of?.disabled,
        onSelect: () => setListing(true),
      });
    }
    if (research) {
      list.push({
        key: "research",
        label: t("ask.research.switch"),
        hint: t("ask.research.switchHint"),
        toggle: true,
        checked: research.on,
        onSelect: () => {
          research.onChange(!research.on);
          close();
        },
      });
    }
    return list;
  }

  return (
    <Popover
      label={t("ask.plus")}
      placement="above"
      className="max-h-96 w-[min(22rem,calc(100vw-2rem))] overflow-y-auto p-1.5"
      trigger={
        <button
          type="button"
          disabled={disabled}
          aria-label={label}
          title={label}
          data-testid="plus-menu"
          onClick={() => setListing(false)}
          className={cn("relative inline-flex h-8 w-8 items-center justify-center rounded text-ink-muted transition-colors hover:bg-surface-muted hover:text-ink disabled:opacity-40", target)}
        >
          <Plus size={18} aria-hidden />
          {missing > 0 && <span aria-hidden data-testid="sources-warning" className="absolute top-1 right-1 size-2 rounded-pill bg-[var(--tranibor-warn,#d97706)]" />}
        </button>
      }
    >
      {(close) => {
        if (listing) return <SourcesList items={items} returnTo={of?.returnTo} />;
        return <MenuList title={t("ask.plus")} entries={entries(close)} onTab={close} />;
      }}
    </Popover>
  );
}
