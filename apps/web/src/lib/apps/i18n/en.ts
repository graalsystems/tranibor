// SPDX-License-Identifier: Apache-2.0
/**
 * The messages of the people of an app, in English: the reference. A catalogue of their own (S112-12), so
 * that a phone never downloads the console's. A story fills the module of its area, under
 * `lib/i18n/messages/`; `appsAdmin` and `appsRollouts` are read by administrators, in the console's.
 */
import { appsShell } from "../../i18n/messages/appsShell.en";
import { appsBlocks } from "../../i18n/messages/appsBlocks.en";
import { appsStart } from "../../i18n/messages/appsStart.en";
import { appsConversation } from "../../i18n/messages/appsConversation.en";
import { appsPhone } from "../../i18n/messages/appsPhone.en";
import { appsFields } from "../../i18n/messages/appsFields.en";
import { appsPage } from "../../i18n/messages/appsPage.en";

export const appEn = {
  ...appsShell,
  ...appsBlocks,
  ...appsStart,
  ...appsConversation,
  ...appsPhone,
  ...appsFields,
  ...appsPage,
};

export type AppMessageKey = keyof typeof appEn;
export type AppMessages = Record<AppMessageKey, string>;
