// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Fingerprint } from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import { ConfirmedGesture } from "@/components/confirmed-gesture";
import { PageHeader } from "@/components/page-header";
import { Button, Card, ErrorNote, Input, ReadState } from "@/components/ui";
import { api, ApiError, IS_MOCK } from "@/lib/api";
import { relative, shortDate } from "@/lib/format";
import { asksForOwnerTicket } from "@/lib/owner-sign-in";
import { ceremonyFailure, createCredential, passkeysSupported } from "@/lib/passkeys";
import type { Passkey } from "@/lib/types";

/**
 * My account › Passkeys, on a personal installation (ADR 0242 §4): register one, list them, remove one.
 *
 * A passkey signs the owner in on the relay door, and re-authenticates them there when a gesture asks for a
 * recent sign-in. It is made for the relay's hostname, so it is registered from a browser that reaches the
 * installation through the relay (a phone paired from the computer, My account › Devices): on the computer's
 * own address the page lists and removes them, and says where to add one. Adding or removing one takes a sign-in
 * less than 10 minutes old: through the relay, the API's step-up sends the person to confirm with a passkey, then
 * back here; on the computer, where the way is a new owner ticket, a command, the removal says to run
 * `tranibor local open` and stays on the page. Removing a passkey signs out every session it opened or last
 * confirmed. The demo mode simulates the relay door.
 */
export default function PasskeysPage() {
  const queryClient = useQueryClient();
  const methods = useQuery({
    queryKey: ["auth-methods"],
    queryFn: () => api.authMethods(),
    staleTime: Infinity,
    retry: false,
    enabled: !IS_MOCK,
  });
  const personal = IS_MOCK || methods.data?.posture === "personal";
  const onTheRelay = IS_MOCK || (methods.data?.door === "relay" && methods.data.methods.includes("passkey"));
  const passkeys = useQuery({
    queryKey: ["my-passkeys"],
    queryFn: () => api.listMyPasskeys(),
    enabled: personal,
  });
  const refresh = () => queryClient.invalidateQueries({ queryKey: ["my-passkeys"] });
  const items = passkeys.data?.items ?? [];

  return (
    <div className="space-y-6">
      <PageHeader
        icon={Fingerprint}
        title="Passkeys"
        description="Sign in through the relay with your device's screen lock: no password, no code to copy."
      />
      {methods.isSuccess && !personal ? (
        <Card title="Passkeys">
          <p className="text-sm">
            Passkeys are how a personal installation signs its owner in through its relay. This installation signs
            in through its identity provider.
          </p>
        </Card>
      ) : (
        <>
          <Card title="Add a passkey">
            {onTheRelay ? (
              <AddPasskey onAdded={refresh} />
            ) : (
              <p className="text-sm" data-testid="passkey-elsewhere">
                A passkey is made for this installation&apos;s relay address, so it is added from a browser that
                reaches it through the relay: pair your phone first (<Link href="/account/devices">My account ›
                Devices</Link>), then add the passkey from the phone. Passkeys are listed and removed here too.
              </p>
            )}
          </Card>
          <Card title="Your passkeys">
            <p className="mb-3 text-xs text-ink-muted">
              Each one signs you in through the relay. Removing one signs out every session it opened or last
              confirmed.
            </p>
            {passkeys.isSuccess && items.length === 0 && (
              <p className="text-sm text-ink-muted">No passkey yet.</p>
            )}
            <ul aria-label="Your passkeys" className="divide-y divide-line">
              {items.map((passkey) => (
                <PasskeyRow key={passkey.id} passkey={passkey} onRemoved={refresh} />
              ))}
            </ul>
            <ReadState lecture={passkeys} quoi="your passkeys" />
          </Card>
        </>
      )}
    </div>
  );
}

/** The registration: a name, then the browser's own dialogue (the device's screen lock). */
function AddPasskey({ onAdded }: { onAdded: () => Promise<unknown> }) {
  const [name, setName] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [added, setAdded] = useState<string | null>(null);
  const supported = IS_MOCK || passkeysSupported();

  async function add() {
    const label = name.trim();
    if (!label) return;
    setBusy(true);
    setError(null);
    setAdded(null);
    try {
      const options = await api.startMyPasskeyRegistration();
      const credential = await createCredential(options.public_key);
      const passkey = await api.registerMyPasskey(label, credential);
      setName("");
      setAdded(passkey.name);
      await onAdded();
    } catch (failure) {
      setError(failure instanceof ApiError ? failure.message : ceremonyFailure(failure));
    } finally {
      setBusy(false);
    }
  }

  if (!supported) {
    return <p className="text-sm">This browser cannot make passkeys: open the console in a recent browser.</p>;
  }
  return (
    <form
      className="space-y-3 text-sm"
      onSubmit={(event) => {
        event.preventDefault();
        void add();
      }}
    >
      <p>
        Name it after the device that keeps it, then confirm with that device&apos;s screen lock: fingerprint,
        face or PIN.
      </p>
      <Input
        aria-label="Passkey name"
        value={name}
        maxLength={80}
        onChange={(event) => setName(event.target.value)}
        placeholder="My phone"
        className="w-full max-w-sm"
      />
      <div>
        <Button type="submit" tone="primary" disabled={busy || !name.trim()}>
          Add a passkey
        </Button>
      </div>
      {added && (
        <p role="status" className="text-xs text-ink-muted">
          “{added}” is added: it signs you in through the relay from now on.
        </p>
      )}
      {error && <ErrorNote>{error}</ErrorNote>}
    </form>
  );
}

/** A removal refused on the computer for a stale sign-in: the way back is a command, which the confirmation names. */
const STALE_ON_THE_COMPUTER =
  "Removing a passkey needs a sign-in less than ten minutes old. Run `tranibor local open` on this computer, then " +
  "remove it again.";

function PasskeyRow({ passkey, onRemoved }: { passkey: Passkey; onRemoved: () => Promise<unknown> }) {
  const facts = [
    `added ${shortDate(passkey.created_at)}`,
    passkey.last_used_at ? `last used ${relative(passkey.last_used_at)}` : "not used yet",
  ];
  return (
    <li data-testid="passkey" className="flex items-start gap-3 py-2.5 first:pt-0 last:pb-0">
      <Fingerprint aria-hidden className="mt-0.5 size-4 shrink-0 text-ink-muted" strokeWidth={1.75} />
      <div className="min-w-0 flex-1">
        <p className="text-sm text-ink">{passkey.name}</p>
        <p className="text-xs text-ink-muted">{facts.join(" · ")}</p>
      </div>
      <ConfirmedGesture
        tonDuBouton="danger"
        question={`Remove the passkey “${passkey.name}”? It no longer signs you in, and every session it opened or last confirmed is signed out, this one too if it did.`}
        confirmer="Remove the passkey"
        action={async () => {
          try {
            await api.deleteMyPasskey(passkey.id);
          } catch (failure) {
            // Through the relay, `request` has already sent the browser to confirm with a passkey.
            if (failure instanceof ApiError && failure.status === 401 && asksForOwnerTicket(failure.problem)) {
              throw new Error(STALE_ON_THE_COMPUTER);
            }
            throw failure;
          }
          await onRemoved();
        }}
      >
        Remove
      </ConfirmedGesture>
    </li>
  );
}
