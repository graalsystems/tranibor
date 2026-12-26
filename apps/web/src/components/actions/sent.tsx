// SPDX-License-Identifier: Apache-2.0
"use client";

import { useMessages } from "@/lib/i18n";
import type { Action } from "@/lib/types";

type Values = Record<string, unknown>;

/** A value as it leaves: a text with its line breaks, a list one entry a line, an object name by name. */
function Value({ value }: { value: unknown }) {
  if (Array.isArray(value) && value.length > 0)
    return (
      <ul className="list-disc space-y-1 pl-5">
        {value.map((entry, index) => (
          <li key={index}>
            <Value value={entry} />
          </li>
        ))}
      </ul>
    );
  if (value !== null && typeof value === "object" && Object.keys(value).length > 0)
    return (
      <div className="border-l border-line pl-3">
        <Named values={value as Values} />
      </div>
    );
  return (
    <span className="whitespace-pre-wrap break-words">
      {typeof value === "string" ? value : JSON.stringify(value)}
    </span>
  );
}

function Named({ values }: { values: Values }) {
  return (
    <dl className="space-y-2">
      {Object.entries(values).map(([name, value]) => (
        <div key={name}>
          <dt className="font-mono text-xs text-ink-muted" data-verbatim>
            {name}
          </dt>
          <dd data-verbatim>
            <Value value={value} />
          </dd>
        </div>
      ))}
    </dl>
  );
}

/**
 * What an effect sends, as whoever decides must read it (S100-14): the arguments of the call with their real
 * values, a text as it will be read there. The API fills the templates in (`Action.sends`). What a step to come
 * will return is named between angle quotes, and the page says so while the effect waits.
 */
export function Sent({ action, position }: { action: Action; position: number }) {
  const { t } = useMessages();
  const spec = action.effects?.[position];
  const template = (spec?.with ?? {}) as Values;
  const sent = (action.sends?.[position] ?? template) as Values;
  const isCall = spec?.effect === "connector.call";
  const values = (isCall ? sent.arguments ?? {} : sent) as Values;
  const waits =
    JSON.stringify(template).includes("effects[") &&
    !action.journal?.some((effect) => effect.position === position);
  return (
    <div className="mt-1 space-y-1" data-testid={`sent-${position}`}>
      {Object.keys(values).length === 0 ? (
        <p className="text-xs text-ink-muted">{t("project.action.sendsNothing")}</p>
      ) : (
        <Named values={values} />
      )}
      {waits && <p className="text-xs text-ink-muted">{t("project.action.sendsLater")}</p>}
    </div>
  );
}
