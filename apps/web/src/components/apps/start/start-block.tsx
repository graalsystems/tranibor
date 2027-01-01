// SPDX-License-Identifier: Apache-2.0
"use client";

/**
 * S112-32: the block `start`, a short form, a microphone and a camera, for a weak network and a phone that
 * locks. One key per gesture, kept until the platform said the work started: a double tap, a retry and a
 * reload start one piece of work.
 */
import Link from "next/link";
import { useCallback, useEffect, useId, useRef, useState, type FormEvent } from "react";
import type { AppStarted, AppStartForm } from "@tranibor/contracts/api";
import { buttonClasses } from "@/components/ui-base";
import { ApiError } from "@/lib/api";
import { appApi } from "@/lib/apps/api";
import { canRecord, useDictation, within } from "@/lib/apps/dictation";
import { useAppMessages } from "@/lib/apps/i18n";
import { FileRefused, preparePhoto } from "@/lib/apps/photos";
import { appStoredName } from "@/lib/stored-names";
import {
  AppFields,
  fieldDefaults,
  fieldErrors,
  fieldNames,
  type AppFieldErrors,
  type AppFieldValues,
} from "../fields";
import type { AppBlockProps } from "../registry";
import { DictateButton } from "./dictate-button";
import { newKey, readDraft, writeDraft, type Draft } from "./draft";
import { PhotosField, type Photo } from "./photos-field";

/** The contract's `AppStart.uploads`. */
const MOST_UPLOADS = 10;

type Failure = "network" | "signIn" | "suspended" | "reused" | "refused";

export function StartBlock(props: AppBlockProps) {
  const { block } = props;
  if (!block.start || block.unavailable) return null;
  // Another block, or another customer, is another form: nothing typed follows it there.
  return (
    <StartForm
      key={`${props.org}/${props.app.slug}/${props.screen}/${block.id}`}
      {...props}
      start={block.start}
    />
  );
}

const lapsed = (expires_at: string) => !(Date.parse(expires_at) > Date.now());

function restore(name: string, start: AppStartForm) {
  const draft = readDraft(name);
  const known = fieldNames(start.form);
  const values: AppFieldValues = fieldDefaults(start.form);
  for (const [field, value] of Object.entries(draft?.values ?? {}))
    if (known.includes(field)) values[field] = value;
  const photos: Photo[] = [];
  const retake: string[] = [];
  for (const kept of draft?.photos ?? []) {
    if (kept.id && kept.expires_at && !lapsed(kept.expires_at))
      photos.push({ ...kept, local: kept.id, state: "done" });
    else retake.push(kept.name);
  }
  return { key: draft?.key ?? newKey(), values, photos, retake };
}

function StartForm({ org, app, screen, block, start }: AppBlockProps & { start: AppStartForm }) {
  const { t } = useAppMessages();
  const name = appStoredName(org, app.slug, `start.${screen}.${block.id}`);
  const [first] = useState(() => restore(name, start));
  const [values, setValues] = useState(first.values);
  const [photos, setPhotos] = useState(first.photos);
  const [retake, setRetake] = useState(first.retake);
  const [errors, setErrors] = useState<AppFieldErrors>({});
  const [sending, setSending] = useState(false);
  const [failure, setFailure] = useState<{ kind: Failure; detail?: string } | null>(null);
  const [started, setStarted] = useState<AppStarted | null>(null);
  const [tooMany, setTooMany] = useState(false);
  const key = useRef(first.key);
  const inFlight = useRef(false);
  const preparing = useRef<Promise<unknown>>(Promise.resolve());
  const removed = useRef(new Set<string>());
  const form = useRef<HTMLFormElement>(null);
  const waitingId = useId();
  const max = Math.min(start.photos, MOST_UPLOADS);

  const draft = useCallback((): Draft | null => {
    const kept = photos
      .filter((p) => p.state !== "type" && p.state !== "size")
      .map(({ name, thumb, id, expires_at }) => ({ name, thumb, id, expires_at }));
    const untouched =
      kept.length === 0 &&
      JSON.stringify(values) === JSON.stringify(fieldDefaults(start.form));
    return untouched ? null : { key: key.current, values, photos: kept };
  }, [values, photos, start.form]);
  useEffect(() => writeDraft(name, draft()), [name, draft]);

  const change = (id: string, next: Partial<Photo>) =>
    setPhotos((all) => all.map((p) => (p.local === id ? { ...p, ...next } : p)));

  const upload = async (local: string, blob: Blob, fileName: string) => {
    change(local, { state: "uploading", blob, name: fileName });
    try {
      const kept = await within(appApi.upload(org, app.slug, blob, fileName), 90_000);
      change(local, { state: "done", id: kept.id, expires_at: kept.expires_at, blob: undefined });
    } catch {
      change(local, { state: "failed" });
    }
  };

  const choose = (files: File[]) => {
    const room = max - photos.filter((p) => p.state !== "type" && p.state !== "size").length;
    setTooMany(files.length > room);
    setStarted(null);
    for (const file of files.slice(0, Math.max(0, room))) {
      const local = newKey();
      setPhotos((all) => [...all, { local, name: file.name, thumb: null, state: "preparing" }]);
      // One photo is decoded at a time: a phone has little memory. The uploads run side by side.
      preparing.current = preparing.current.then(async () => {
        if (removed.current.has(local)) return;
        try {
          const ready = await preparePhoto(file);
          if (removed.current.has(local)) return;
          change(local, { thumb: ready.thumb });
          void upload(local, ready.blob, ready.name);
        } catch (refusal) {
          change(local, {
            state: refusal instanceof FileRefused ? refusal.reason : "type",
          });
        }
      });
    }
  };

  const dictated = start.dictate ?? null;
  const dictation = useDictation(
    (recording, fileName) => appApi.transcribe(org, app.slug, recording, fileName),
    (text) => {
      if (!dictated) return;
      setStarted(null);
      setErrors(({ [dictated]: _filled, ...others }) => others);
      setValues((now) => {
        const before = String(now[dictated] ?? "").trimEnd();
        return { ...now, [dictated]: before ? `${before}\n${text}` : text };
      });
    },
  );
  const microphone = !!dictated && app.features.includes("transcription") && canRecord();

  const blocked = photos.some((p) => p.state === "preparing" || p.state === "uploading")
    ? t("appsStart.waitPhotos")
    : photos.some((p) => p.state === "failed")
      ? t("appsStart.photoNotSent")
      : dictation.state !== "idle"
        ? t("appsStart.waitVoice")
        : null;

  const send = async () => {
    // A ref, not the state: two taps arrive before the button is drawn disabled.
    if (inFlight.current || blocked) return;
    const wrong = fieldErrors(start.form, values, t);
    setErrors(wrong);
    if (Object.keys(wrong).length > 0) {
      requestAnimationFrame(() =>
        form.current?.querySelector<HTMLElement>("[aria-invalid='true']")?.focus(),
      );
      return;
    }
    const old = photos.filter((p) => p.expires_at && lapsed(p.expires_at));
    if (old.length > 0) {
      setPhotos(photos.filter((p) => !old.includes(p)));
      setRetake(old.map((p) => p.name));
      return;
    }
    inFlight.current = true;
    setSending(true);
    setFailure(null);
    setStarted(null);
    // Written before the request: a phone that locks now still has the key when it comes back.
    writeDraft(name, {
      key: key.current,
      values,
      photos: draft()?.photos ?? [],
    });
    try {
      const uploads = photos.flatMap((p) => (p.state === "done" && p.id ? [p.id] : []));
      const answer = await within(
        appApi.start(
          org,
          app.slug,
          { screen, block: block.id, values, ...(uploads.length ? { uploads } : {}) },
          key.current,
        ),
        60_000,
      );
      writeDraft(name, null);
      key.current = newKey();
      setStarted(answer);
      setValues(fieldDefaults(start.form));
      setPhotos([]);
      setRetake([]);
      setTooMany(false);
    } catch (error) {
      const api = error instanceof ApiError ? error : null;
      setFailure(
        !api || api.status >= 500
          ? { kind: "network" }
          : api.status === 401
            ? { kind: "signIn" }
            : api.problem.code === "app_suspended"
              ? { kind: "suspended" }
              : api.problem.code === "key_reused"
                ? { kind: "reused" }
                : { kind: "refused", detail: api.problem.detail ?? api.problem.title },
      );
    } finally {
      inFlight.current = false;
      setSending(false);
    }
  };

  const submit = (event: FormEvent) => {
    event.preventDefault();
    void send();
  };

  const at = `/a/${encodeURIComponent(org)}/${encodeURIComponent(app.slug)}`;
  const appears = app.screens.find((s) => s.id === started?.screen);

  return (
    <section className="flex min-w-0 flex-col gap-3">
      {block.title && (
        <h2 className="text-lg font-semibold text-ink [overflow-wrap:anywhere]">
          <bdi>{block.title}</bdi>
        </h2>
      )}
      {started && (
        <div
          role="status"
          // Send is at the foot of the form, and what answers it is above: bring it to the person.
          ref={(node) => node?.scrollIntoView?.({ block: "nearest" })}
          className="rounded border border-line-strong bg-surface-muted p-3">
          <p className="font-medium text-ink">
            <bdi>{started.done ?? start.done ?? t("appsStart.sent")}</bdi>
          </p>
          {appears && (
            <Link
              className="inline-flex min-h-11 items-center underline"
              href={`${at}/s/${encodeURIComponent(appears.id)}`}
            >
              {t("appsStart.see", { screen: appears.title })}
            </Link>
          )}
        </div>
      )}
      <form ref={form} noValidate onSubmit={submit} className="flex flex-col gap-4">
        <AppFields
          schema={start.form}
          values={values}
          errors={errors}
          disabled={sending}
          currency={app.currency}
          long={dictated ? [dictated] : []}
          onChange={(next) => {
            setValues(next);
            setStarted(null);
            if (Object.keys(errors).length > 0) setErrors(fieldErrors(start.form, next, t));
          }}
          after={(field) =>
            microphone && field === dictated ? (
              <DictateButton dictation={dictation} disabled={sending} />
            ) : null
          }
        />
        {retake.length > 0 && (
          <p role="alert" className="text-sm text-danger-text [overflow-wrap:anywhere]">
            {t("appsStart.retake", { names: retake.join(", ") })}
          </p>
        )}
        {max > 0 && (
          <PhotosField
            photos={photos}
            max={max}
            disabled={sending}
            onChoose={choose}
            onRetry={(photo) => {
              if (photo.blob) void upload(photo.local, photo.blob, photo.name);
            }}
            onRemove={(photo) => {
              removed.current.add(photo.local);
              setTooMany(false);
              setPhotos((all) => all.filter((p) => p.local !== photo.local));
            }}
          />
        )}
        {tooMany && (
          <p role="alert" className="text-sm text-danger-text">
            {t("appsStart.tooMany", { max })}
          </p>
        )}
        {failure && (
          <div role="alert" className="flex flex-col gap-2 text-sm text-danger-text">
            <p>
              {t(
                failure.kind === "network"
                  ? "appsStart.notSent"
                  : failure.kind === "signIn"
                    ? "appsStart.signInAgain"
                    : failure.kind === "suspended"
                      ? "appsStart.suspended"
                      : failure.kind === "reused"
                        ? "appsStart.alreadyArrived"
                        : "appsStart.refused",
              )}
            </p>
            {failure.detail && (
              <p className="[overflow-wrap:anywhere]">
                <bdi>{failure.detail}</bdi>
              </p>
            )}
            {failure.kind === "signIn" && (
              <Link className="inline-flex min-h-11 items-center underline" href={`${at}/sign-in`}>
                {t("appsStart.signIn")}
              </Link>
            )}
            {failure.kind === "reused" && (
              <button
                type="button"
                className={buttonClasses("secondary", "lg", "min-h-12")}
                onClick={() => {
                  key.current = newKey();
                  void send();
                }}
              >
                {t("appsStart.sendAsNew")}
              </button>
            )}
          </div>
        )}
        <button
          type="submit"
          className={buttonClasses("accent", "lg", "min-h-12 w-full whitespace-normal py-2")}
          disabled={sending || !!blocked}
          aria-describedby={blocked ? waitingId : undefined}
        >
          {sending ? t("appsStart.sending") : <bdi>{start.label}</bdi>}
        </button>
        {blocked && (
          <p id={waitingId} className="text-sm text-ink-muted">
            {blocked}
          </p>
        )}
      </form>
    </section>
  );
}
