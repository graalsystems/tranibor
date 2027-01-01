// SPDX-License-Identifier: Apache-2.0
"use client";

import { fileReference, SentFile } from "@/components/actions/sent-file";
import { Alert } from "@/components/ui";
import { artifactDownloadUrl } from "@/lib/api";
import { humanSize } from "@/lib/artifacts";
import { useMessages } from "@/lib/i18n";
import type { Action } from "@/lib/types";

type Values = Record<string, unknown>;

/** What the workflow wrote at the same place, to tell a template the API kept from a text that leaves. */
const at = (template: unknown, key: string | number): unknown =>
  template !== null && typeof template === "object" ? (template as Values)[key] : undefined;

/** The API keeps a template when nothing says for certain what it will give: the page must not pass it for text. */
const isKept = (value: string, template: unknown): boolean => value === template && /\{\{|\{%/.test(value);

/** A value as it leaves: a text with its line breaks, a list one entry a line, an object name by name. */
function Value({ value, template, itemId }: { value: unknown; template: unknown; itemId?: string | null }) {
  const { t } = useMessages();
  const file = itemId && typeof value === "string" ? fileReference(value) : null;
  if (itemId && file) return <SentFile itemId={itemId} file={file} />;
  if (typeof value === "string" && isKept(value, template))
    return (
      <Alert tone="waiting" title={t("project.action.notKnownYet")}>
        <p>{t("project.action.notKnownYetText")}</p>
        <code className="whitespace-pre-wrap break-words text-xs">{value}</code>
      </Alert>
    );
  if (Array.isArray(value) && value.length > 0)
    return (
      <ul className="list-disc space-y-1 pl-5">
        {value.map((entry, index) => (
          <li key={index}>
            <Value value={entry} template={at(template, index)} itemId={itemId} />
          </li>
        ))}
      </ul>
    );
  if (value !== null && typeof value === "object" && Object.keys(value).length > 0)
    return (
      <div className="border-l border-line pl-3">
        <Named values={value as Values} template={template} itemId={itemId} />
      </div>
    );
  return (
    <span className="whitespace-pre-wrap break-words">
      {typeof value === "string" ? value : JSON.stringify(value)}
    </span>
  );
}

/** A file of the work item as the platform resolved it (ADR 0395): the revision that will be read, not a text. */
type Attached = { artifact: string; version: number; digest: string; name: string; media_type: string; bytes: number };

/** The files of one argument, a line each. The link reads the pinned revision with the reader's own rights. */
function Files({ item, value }: { item: string; value: unknown }) {
  return (
    <ul className="space-y-1">
      {([value].flat() as Attached[]).map((file) => (
        <li key={`${file.artifact}@${file.version}`} className="flex flex-wrap gap-x-2">
          <a
            className="break-all font-mono text-primary-text underline"
            href={artifactDownloadUrl(item, `${file.artifact}@${file.version}`)}
            download
          >
            {file.name}
          </a>
          <span className="text-xs text-ink-muted">
            {file.media_type} · {humanSize(file.bytes)} ·{" "}
            <code title={file.digest}>{file.digest.replace(/^sha256:/, "").slice(0, 12)}</code>
          </span>
        </li>
      ))}
    </ul>
  );
}

type Attachments = { item: string; names: string[] };

function Named({
  values,
  template,
  itemId,
  attached,
}: {
  values: Values;
  template: unknown;
  itemId?: string | null;
  attached?: Attachments;
}) {
  return (
    <dl className="space-y-2">
      {Object.entries(values).map(([name, value]) => (
        <div key={name}>
          <dt className="font-mono text-xs text-ink-muted" data-verbatim>
            {name}
          </dt>
          <dd data-verbatim>
            {attached?.names.includes(name) ? (
              <Files item={attached.item} value={value} />
            ) : (
              <Value value={value} template={at(template, name)} itemId={itemId} />
            )}
          </dd>
        </div>
      ))}
    </dl>
  );
}

/**
 * What an effect sends, as whoever decides must read it (S100-14): the arguments of the call with their real
 * values, a text as it will be read there. The API fills the templates in (`Action.sends`). What a step to come
 * will return is named between angle quotes, and the page says so while the effect waits. A text the API cannot be
 * certain of keeps its template: it is shown as a warning, never as a text.
 */
export function Sent({ action, position }: { action: Action; position: number }) {
  const { t } = useMessages();
  const spec = action.effects?.[position];
  const template = (spec?.with ?? {}) as Values;
  const sent = (action.sends?.[position] ?? template) as Values;
  const isCall = spec?.effect === "connector.call";
  // What an agent wrote is data: it leaves as it is, `{{ }}` included, so nothing in it is a template kept.
  const written = (spec as Values | undefined)?.as_written === true;
  const values = (isCall ? sent.arguments ?? {} : sent) as Values;
  // Only the platform writes this mark: an object that merely looks like a file is shown as the values it is.
  const files = ((spec as Values | undefined)?.files ?? []) as string[];
  const attached = isCall && action.work_item_id ? { item: action.work_item_id, names: files } : undefined;
  const waits =
    !written &&
    /effects\[.*‹/s.test(JSON.stringify(template) + JSON.stringify(sent)) &&
    !action.journal?.some((effect) => effect.position === position);
  return (
    <div className="mt-1 space-y-1" data-testid={`sent-${position}`}>
      {Object.keys(values).length === 0 ? (
        <p className="text-xs text-ink-muted">{t("project.action.sendsNothing")}</p>
      ) : (
        <Named
          values={values}
          template={written ? undefined : isCall ? template.arguments : template}
          attached={attached}
          itemId={action.work_item_id}
        />
      )}
      {waits && <p className="text-xs text-ink-muted">{t("project.action.sendsLater")}</p>}
    </div>
  );
}
