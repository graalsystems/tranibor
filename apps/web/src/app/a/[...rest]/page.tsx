// SPDX-License-Identifier: Apache-2.0
import { notFound } from "next/navigation";

/** An address under `/a/` that names no page is answered by `/a/`'s own page, never the console's. */
export default function UnknownAppAddress() {
  notFound();
}
