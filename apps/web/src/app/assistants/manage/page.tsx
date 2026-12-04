// SPDX-License-Identifier: Apache-2.0
import { InstallationsList } from "@/components/assistants/installations-list";

/** The installations the owners manage, as a table with its creation page (S63-18, ADR 0265). */
export default function ManageAssistantsPage() {
  return <InstallationsList />;
}
