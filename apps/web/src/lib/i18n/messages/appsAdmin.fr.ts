// SPDX-License-Identifier: Apache-2.0
// The French sentences of the partner's page of customers (S112-34) (ADR 0241). The whole-file marker below covers the ratchet; the
// added-lines check of a pull request does not read it, so every message line also carries `lang: fr-ok`.
// lang: fr-ok-file
import type { appsAdmin as english } from "./appsAdmin.en";

export const appsAdmin: Record<keyof typeof english, string> = {
  "appsAdmin.addCustomer": "Ajouter un client", // lang: fr-ok
};
