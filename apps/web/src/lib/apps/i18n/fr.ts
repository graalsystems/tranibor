// SPDX-License-Identifier: Apache-2.0
/** The messages of the people of an app, in French: the same keys as `en.ts`, fetched only to be read. */
import type { AppMessages } from "./en";
import { appsShell } from "../../i18n/messages/appsShell.fr";
import { appsBlocks } from "../../i18n/messages/appsBlocks.fr";
import { appsStart } from "../../i18n/messages/appsStart.fr";
import { appsConversation } from "../../i18n/messages/appsConversation.fr";
import { appsPhone } from "../../i18n/messages/appsPhone.fr";
import { appsFields } from "../../i18n/messages/appsFields.fr";
import { appsPage } from "../../i18n/messages/appsPage.fr";

export const appFr: AppMessages = {
  ...appsShell,
  ...appsBlocks,
  ...appsStart,
  ...appsConversation,
  ...appsPhone,
  ...appsFields,
  ...appsPage,
};
