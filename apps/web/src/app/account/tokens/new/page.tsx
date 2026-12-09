// SPDX-License-Identifier: Apache-2.0
"use client";

import { NewAccessToken } from "@/components/account/access-tokens";

/** Create an access token: the creation page of the tokens' list on My account (ADR 0265 §4). */
export default function NewTokenPage() {
  return <NewAccessToken />;
}
