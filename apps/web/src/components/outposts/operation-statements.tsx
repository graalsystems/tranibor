// SPDX-License-Identifier: Apache-2.0
"use client";

import { richMessage } from "@/components/admin/rich-message";
import { Badge, Button, EngineSentence, ErrorNote } from "@/components/ui";
import { useMessages } from "@/lib/i18n";
import {
  hasKeyArgument,
  type DeliveryDraft,
  type DeliveryStatement,
} from "@/lib/outposts";
import type { ConnectorOperation } from "@/lib/types";

/** What the API said when it refused a change of the rule: its sentence, and the statements it named. */
export interface StatementRefusal {
  detail: string | null;
  fields: Partial<Record<DeliveryStatement, string>>;
}

/**
 * How a write through an outpost is delivered (ADR 0149 §5-6), in the operation's rule. Such a write is
 * delivered at most once: when the instance that claimed it never answers, nobody knows whether the
 * outpost's server made it. It is opened (`allowed` or `approval`) only when its rule says one of two
 * things, and silence opens nothing: the operation takes the platform's idempotency key
 * (`platform_arguments: ["action_key"]`), or an in-doubt outcome is accepted for it, explicitly
 * (`in_doubt_accepted`). What is ticked here leaves with the next policy that opens the write, or alone
 * with "Set". The API judges the rule as the change would leave it, and its refusals are shown as it gives
 * them: its sentence, and its words under each statement it names.
 */
export function OperationStatements({
  id,
  operation,
  draft,
  stored,
  refused,
  onChange,
  onSave,
}: {
  id: string;
  operation: ConnectorOperation;
  draft: DeliveryDraft;
  stored: DeliveryDraft;
  refused: StatementRefusal | null;
  onChange: (draft: DeliveryDraft) => void;
  onSave: () => void;
}) {
  const { t } = useMessages();
  // A key the server would never read promises nothing: the API refuses it. One already stated can be withdrawn.
  const keyArgument = hasKeyArgument(operation);
  const keyClosed = !keyArgument && !stored.key;
  const changed =
    draft.key !== stored.key || draft.accepted !== stored.accepted;
  const saysNeither = !stored.key && !stored.accepted;
  return (
    <div
      className="space-y-2 rounded border border-line p-3 text-sm"
      data-testid={`delivery-${operation.name}`}
      role="group"
      aria-labelledby={`${id}-title`}
    >
      <div className="flex flex-wrap items-center gap-2">
        <strong id={`${id}-title`}>
          {t("admin.statements.title", { operation: operation.name })}
        </strong>
        {saysNeither ? (
          <Badge tone="warn" data-testid={`delivery-state-${operation.name}`}>
            {t("admin.statements.saysNeither")}
          </Badge>
        ) : (
          <Badge tone="ok" data-testid={`delivery-state-${operation.name}`}>
            {stored.key && stored.accepted
              ? t("admin.statements.both")
              : stored.key
                ? t("admin.statements.takesKey")
                : t("admin.statements.doubtAccepted")}
          </Badge>
        )}
      </div>
      <p className="text-xs text-ink-muted">
        {richMessage(t("admin.statements.intro"), {
          allowed: <code>allowed</code>,
          approval: <code>approval</code>,
        })}
      </p>
      <label className="flex items-start gap-2">
        <input
          type="checkbox"
          className="mt-1"
          checked={draft.key}
          disabled={keyClosed}
          aria-describedby={`${id}-key-help`}
          onChange={(event) =>
            onChange({ ...draft, key: event.target.checked })
          }
        />
        <span>
          {richMessage(t("admin.statements.keyLabel"), {
            code: <code>action_key</code>,
          })}
          <span id={`${id}-key-help`} className="block text-xs text-ink-muted">
            {keyArgument
              ? t("admin.statements.keyHelp")
              : t("admin.statements.keyClosed")}
          </span>
          {refused?.fields.platform_arguments && (
            <span
              className="block text-xs text-danger-text"
              data-testid={`refused-platform_arguments-${operation.name}`}
            >
              <EngineSentence text={refused.fields.platform_arguments} />
            </span>
          )}
        </span>
      </label>
      <label className="flex items-start gap-2">
        <input
          type="checkbox"
          className="mt-1"
          checked={draft.accepted}
          aria-describedby={`${id}-doubt-help`}
          onChange={(event) =>
            onChange({ ...draft, accepted: event.target.checked })
          }
        />
        <span>
          {richMessage(t("admin.statements.doubtLabel"), {
            code: <code>in_doubt_accepted</code>,
          })}
          <span
            id={`${id}-doubt-help`}
            className="block text-xs text-ink-muted"
          >
            {richMessage(t("admin.statements.doubtHelp"), {
              code: <code>in_doubt</code>,
            })}
          </span>
          {refused?.fields.in_doubt_accepted && (
            <span
              className="block text-xs text-danger-text"
              data-testid={`refused-in_doubt_accepted-${operation.name}`}
            >
              <EngineSentence text={refused.fields.in_doubt_accepted} />
            </span>
          )}
        </span>
      </label>
      <div className="flex flex-wrap items-center gap-2">
        <Button size="sm" onClick={onSave} disabled={!changed}>
          {t("admin.statements.set")}
        </Button>
        {changed && (
          <span className="text-xs text-ink-muted">
            {t("admin.statements.alsoSent")}
          </span>
        )}
      </div>
      {refused?.detail && (
        <div data-testid={`delivery-refusal-${operation.name}`}>
          <ErrorNote>
            <EngineSentence text={refused.detail} />
          </ErrorNote>
        </div>
      )}
    </div>
  );
}
