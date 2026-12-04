// SPDX-License-Identifier: Apache-2.0
"use client";

import { Field, Input, Label, Textarea } from "@/components/ui";
import { familyLabel, type Family } from "@/lib/egress";
import { useMessages } from "@/lib/i18n";

const FAMILIES: readonly Family[] = ["api", "workers", "runners"];

export interface RuleValues {
  ports: string;
  usedBy: Family[];
  reason: string;
}

/**
 * What a rule says besides its host (OR-1204-16): its ports, the pod families that call it, and why.
 * The creation page and a rule's own page share it; the host is the creation page's alone.
 */
export function EgressRuleFields({
  values,
  onChange,
  disabled,
}: {
  values: RuleValues;
  onChange: (values: RuleValues) => void;
  disabled?: boolean;
}) {
  const { t } = useMessages();
  function toggle(family: Family) {
    const usedBy = values.usedBy.includes(family)
      ? values.usedBy.filter((f) => f !== family)
      : FAMILIES.filter((f) => f === family || values.usedBy.includes(f));
    onChange({ ...values, usedBy });
  }
  return (
    <>
      <Field
        label={t("admin.egress.portsField")}
        hint={t("admin.egress.portsHint")}
      >
        {(props) => (
          <Input
            {...props}
            value={values.ports}
            disabled={disabled}
            onChange={(event) =>
              onChange({ ...values, ports: event.target.value })
            }
            className="max-w-xs"
          />
        )}
      </Field>
      <fieldset className="space-y-1.5" disabled={disabled}>
        <legend>
          <Label>{t("admin.egress.calledBy")}</Label>
        </legend>
        <div className="flex flex-wrap gap-4 text-sm">
          {FAMILIES.map((family) => (
            <label key={family} className="flex items-center gap-2">
              <input
                type="checkbox"
                checked={values.usedBy.includes(family)}
                onChange={() => toggle(family)}
                className="size-4 accent-[var(--tranibor-accent)]"
              />
              {familyLabel(family)}
            </label>
          ))}
        </div>
      </fieldset>
      <Field
        label={t("admin.egress.reasonField")}
        hint={t("admin.egress.reasonHint")}
      >
        {(props) => (
          <Textarea
            {...props}
            rows={2}
            maxLength={500}
            value={values.reason}
            disabled={disabled}
            onChange={(event) =>
              onChange({ ...values, reason: event.target.value })
            }
          />
        )}
      </Field>
    </>
  );
}
