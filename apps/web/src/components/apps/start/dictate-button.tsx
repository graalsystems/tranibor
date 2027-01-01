// SPDX-License-Identifier: Apache-2.0
"use client";

/** The microphone under the field it fills (S112-32). */
import { buttonClasses } from "@/components/ui-base";
import type { useDictation } from "@/lib/apps/dictation";
import { useAppMessages, type AppMessageKey } from "@/lib/apps/i18n";

/** Where a person lets the microphone back in differs from one system to the next. */
function refusedKey(): AppMessageKey {
  const agent = navigator.userAgent;
  if (/iPhone|iPad|iPod/.test(agent)) return "appsStart.micRefusedIos";
  if (/Android/.test(agent)) return "appsStart.micRefusedAndroid";
  return "appsStart.micRefused";
}

const time = (seconds: number) =>
  `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, "0")}`;

export function DictateButton({
  dictation,
  disabled,
}: {
  dictation: ReturnType<typeof useDictation>;
  disabled?: boolean;
}) {
  const { t } = useAppMessages();
  const { state, error, level, seconds } = dictation;
  const recording = state === "recording";
  const said = error
    ? t(
        error === "refused"
          ? refusedKey()
          : error === "noMicrophone"
            ? "appsStart.noMicrophone"
            : error === "nothing"
              ? "appsStart.nothingHeard"
              : error === "off"
                ? "appsStart.dictationOff"
                : error === "busy"
                  ? "appsStart.dictationBusy"
                  : "appsStart.dictationFailed",
      )
    : null;

  return (
    <div className="mt-1 flex flex-col gap-2">
      {state === "failed" ? (
        <div className="flex flex-wrap gap-2">
          <button
            type="button"
            className={buttonClasses("accent", "lg", "min-h-12 flex-1")}
            disabled={disabled}
            onClick={() => void dictation.retry()}
          >
            {t("appsStart.tryAgain")}
          </button>
          <button
            type="button"
            className={buttonClasses("secondary", "lg", "min-h-12")}
            disabled={disabled}
            onClick={dictation.discard}
          >
            {t("appsStart.deleteRecording")}
          </button>
        </div>
      ) : (
        <button
          type="button"
          className={buttonClasses(recording ? "danger" : "secondary", "lg", "min-h-12 w-full")}
          disabled={disabled || state === "starting" || state === "transcribing"}
          onClick={() => (recording ? dictation.stop() : void dictation.start())}
        >
          <svg aria-hidden viewBox="0 0 24 24" className="size-5" fill="none" stroke="currentColor" strokeWidth="2">
            {recording ? (
              <rect x="6" y="6" width="12" height="12" rx="1" fill="currentColor" />
            ) : (
              <path d="M12 3a3 3 0 0 0-3 3v6a3 3 0 0 0 6 0V6a3 3 0 0 0-3-3ZM5 11a7 7 0 0 0 14 0M12 18v3" />
            )}
          </svg>
          {recording
            ? t("appsStart.stop", { time: time(seconds) })
            : state === "transcribing"
              ? t("appsStart.transcribing")
              : t("appsStart.dictate")}
        </button>
      )}
      {recording && (
        <div aria-hidden className="h-1.5 overflow-hidden rounded bg-surface-sunken">
          <div
            data-testid="level"
            className="h-full bg-primary transition-[width] duration-100"
            style={{ width: `${Math.round(level * 100)}%` }}
          />
        </div>
      )}
      {said && (
        <p role="alert" className="text-sm text-danger-text">
          {said}
        </p>
      )}
    </div>
  );
}
