// SPDX-License-Identifier: Apache-2.0
"use client";

/** Signing in again: the address, then six digits in one field, sent at the sixth. */
import { useEffect, useRef, useState, type FormEvent } from "react";
import { useRouter } from "next/navigation";
import { Input } from "@/components/ui-base";
import { ApiError } from "@/lib/api";
import { publicAppApi } from "@/lib/apps/api";
import { useAppMessages, type AppMessageKey } from "@/lib/apps/i18n";
import { phone } from "@/lib/apps/native";
import { appPath, isNoNetwork } from "@/lib/apps/session";
import { Door } from "./door";
import { deviceName, TOUCH_BUTTON, TOUCH_FIELD, Words } from "./parts";

export function SignIn({ org, app }: { org: string; app: string }) {
  return (
    <Door org={org} app={app}>
      {() => <Code org={org} app={app} />}
    </Door>
  );
}

const said = (error: unknown): AppMessageKey => {
  const status = error instanceof ApiError ? error.status : 0;
  if (status === 429) return "appsShell.tooMany";
  if (isNoNetwork(error)) return "appsShell.noNetworkYet";
  return status === 422 ? "appsShell.codeDead" : "appsShell.failed";
};

function Code({ org, app }: { org: string; app: string }) {
  const { t } = useAppMessages();
  const router = useRouter();
  const [email, setEmail] = useState("");
  const [asked, setAsked] = useState(false);
  const [code, setCode] = useState("");
  const [busy, setBusy] = useState(false);
  const [refused, setRefused] = useState<AppMessageKey | null>(null);
  const field = useRef<HTMLInputElement>(null);
  // The field is focused when it appears, and again once a refusal gave it back.
  useEffect(() => {
    if (asked && !busy) field.current?.focus();
  }, [asked, busy]);

  const ask = async (event?: FormEvent) => {
    event?.preventDefault();
    setBusy(true);
    setRefused(null);
    try {
      await publicAppApi.askSignInCode(org, app, { email: email.trim() });
      setAsked(true);
      setCode("");
    } catch (error) {
      setRefused(said(error));
    }
    setBusy(false);
  };

  const type = async (text: string) => {
    const digits = text.replace(/\D/g, "").slice(0, 6);
    setCode(digits);
    if (digits.length < 6 || busy) return;
    setBusy(true);
    setRefused(null);
    try {
      // Inside the phone application it signs in itself, or the web view would hold a session of its own.
      const application = phone();
      if (application) await application.signIn(org, app, email.trim(), digits);
      else
        await publicAppApi.signIn(org, app, {
          email: email.trim(),
          code: digits,
          client: "browser",
          device_name: deviceName(navigator.userAgent),
        });
      router.replace(appPath(org, app));
    } catch (error) {
      setRefused(said(error));
      setCode("");
      setBusy(false);
    }
  };

  const alert = refused && (
    <p role="alert" className="text-danger-text">
      {t(refused)}
    </p>
  );
  if (!asked)
    return (
      <form className="flex flex-col gap-3" onSubmit={ask}>
        <h2 className="text-lg text-ink">{t("appsShell.signInTitle")}</h2>
        <label className="flex flex-col gap-1">
          {t("appsShell.email")}
          <Input
            type="email"
            autoComplete="email"
            required
            maxLength={254}
            className={TOUCH_FIELD}
            value={email}
            onChange={(event) => setEmail(event.target.value)}
          />
        </label>
        {alert}
        <button type="submit" className={TOUCH_BUTTON()} disabled={busy}>
          {t("appsShell.sendCode")}
        </button>
      </form>
    );
  return (
    <div className="flex flex-col gap-3">
      <h2 className="text-lg text-ink">{t("appsShell.signInTitle")}</h2>
      <p>
        <Words>{t("appsShell.codeSent", { email: email.trim() })}</Words>
      </p>
      <label className="flex flex-col gap-1">
        {t("appsShell.code")}
        <Input
          ref={field}
          type="text"
          inputMode="numeric"
          autoComplete="one-time-code"
          className="min-h-14 text-center text-2xl tracking-[0.4em]"
          value={code}
          disabled={busy}
          onChange={(event) => void type(event.target.value)}
        />
      </label>
      {alert}
      <button type="button" className={TOUCH_BUTTON("secondary")} disabled={busy} onClick={() => void ask()}>
        {t("appsShell.newCode")}
      </button>
      <button
        type="button"
        className={TOUCH_BUTTON("ghost")}
        onClick={() => {
          setAsked(false);
          setRefused(null);
        }}
      >
        {t("appsShell.changeAddress")}
      </button>
    </div>
  );
}
