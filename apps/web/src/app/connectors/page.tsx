// SPDX-License-Identifier: Apache-2.0
import { redirect } from "next/navigation";

/** The Connectors space opens on what the organisation has installed. */
export default function ConnectorsIndex(): never {
  redirect("/connectors/installed");
}
