// SPDX-License-Identifier: Apache-2.0
"use client";

/**
 * Who draws what in an app (S112-12), and the only file that knows it. Each component is loaded when it is
 * first drawn, from the file its story owns; a story replaces its own file and never edits this one. A story
 * that needs another's drawing takes it from here (`import { BlockView } from "@/components/apps/registry"`).
 */
import dynamic from "next/dynamic";
import type { AppBlock, AppScreen, MyApp } from "@tranibor/contracts/api";

/** One block of a screen; `screen` is the screen's id, `org` and `app.slug` address the API. */
export type AppBlockProps = {
  org: string;
  app: MyApp;
  screen: string;
  block: AppBlock;
};
/** A screen a partner drew a page for (`MyAppScreen.page`), with its blocks, which the page asks for. */
export type AppPageProps = { org: string; app: MyApp; screen: AppScreen };
/** The account screen's entry about the phone: nothing in a browser. */
export type PhoneSettingsProps = { org: string; app: MyApp };

/** S112-31. */
export const BlockView = dynamic<AppBlockProps>(
  () => import("./blocks/block-view").then((m) => m.BlockView),
  { ssr: false },
);
/** S112-32. */
export const StartBlock = dynamic<AppBlockProps>(
  () => import("./start/start-block").then((m) => m.StartBlock),
  { ssr: false },
);
/** S112-46. */
export const ConversationBlock = dynamic<AppBlockProps>(
  () =>
    import("./conversation/conversation-block").then((m) => m.ConversationBlock),
  { ssr: false },
);
/** S112-41. */
export const AppPage = dynamic<AppPageProps>(
  () => import("./app-page").then((m) => m.AppPage),
  { ssr: false },
);
/** S112-54. */
export const PhoneSettings = dynamic<PhoneSettingsProps>(
  () => import("./phone-settings").then((m) => m.PhoneSettings),
  { ssr: false },
);
