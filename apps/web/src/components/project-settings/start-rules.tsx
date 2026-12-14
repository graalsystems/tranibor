// SPDX-License-Identifier: Apache-2.0
"use client";

import { useState } from "react";
import { ConfirmDialog } from "@/components/confirm-dialog";
import { MultiCombobox } from "@/components/pickers/combobox";
import { Button, Card, Drawer, Empty, ErrorNote, Field, Input } from "@/components/ui";
import { useMessages } from "@/lib/i18n";
import { type ProjectConfigValue, useProjectConfigPatch } from "@/lib/project-config";
import { ruleOf, sameRule, startsOf, type StartRule } from "@/lib/triggers";

const rulesOf = (config: ProjectConfigValue) => startsOf(config).start_rules ?? [];

/** A rule's conditions in words: "type Incident, state New or 1, labelled payroll". */
function useSentence() {
  const { t, locale } = useMessages();
  const and = new Intl.ListFormat(locale, { type: "conjunction" });
  const or = new Intl.ListFormat(locale, { type: "disjunction" });
  return (rule: StartRule) =>
    and.format([
      ...(rule.item_type ? [t("project.triggers.rules.type", { type: rule.item_type })] : []),
      ...(rule.states?.length ? [t("project.triggers.rules.state", { states: or.format(rule.states) })] : []),
      ...(rule.labels_all?.length ? [t("project.triggers.rules.all", { labels: and.format(rule.labels_all) })] : []),
      ...(rule.labels_any?.length ? [t("project.triggers.rules.any", { labels: rule.labels_any.join(", ") })] : []),
    ]);
}

/** The rules that start an external tracker's tickets without `agent-ready` (S56-03), one sentence each (S56-06). */
export function StartRules({ slug, rules }: { slug: string; rules: StartRule[] }) {
  const { t } = useMessages();
  const sentence = useSentence();
  const [editing, setEditing] = useState<{ rule?: StartRule } | null>(null);
  const [removing, setRemoving] = useState<StartRule | null>(null);
  const [said, setSaid] = useState<string | null>(null);
  const { write } = useProjectConfigPatch(slug);
  const add = (
    <Button size="sm" onClick={() => setEditing({})}>
      {t("project.triggers.rules.add")}
    </Button>
  );
  return (
    <Card
      title={t("project.triggers.rules.title")}
      data-testid="start-rules"
      action={rules.length > 0 ? add : undefined}
    >
      <p className="mb-3 max-w-3xl text-sm text-ink-muted">{t("project.triggers.rules.lead")}</p>
      {rules.length === 0 ? (
        <Empty title={t("project.triggers.rules.noneTitle")} action={add}>
          {t("project.triggers.rules.none")}
        </Empty>
      ) : (
        <ul className="divide-y divide-line border-y border-line text-sm">
          {rules.map((rule, index) => {
            const name = t("project.triggers.rules.named", { n: index + 1 });
            return (
              <li key={index} className="flex flex-wrap items-center justify-between gap-2 py-2">
                <span>{t("project.triggers.rules.starts", { conditions: sentence(rule) })}</span>
                <span className="flex gap-2">
                  <Button
                    size="sm"
                    onClick={() => setEditing({ rule })}
                    aria-label={t("project.triggers.editNamed", { name })}
                  >
                    {t("project.triggers.edit")}
                  </Button>
                  <Button
                    size="sm"
                    onClick={() => setRemoving(rule)}
                    aria-label={t("project.triggers.removeNamed", { name })}
                  >
                    {t("project.triggers.remove")}
                  </Button>
                </span>
              </li>
            );
          })}
        </ul>
      )}
      <p role="status" className="mt-3 text-sm text-ok empty:hidden">
        {said}
      </p>
      <Drawer
        open={editing !== null}
        onClose={() => setEditing(null)}
        title={editing?.rule ? t("project.triggers.rules.editing") : t("project.triggers.rules.new")}
      >
        {editing && (
          <RuleForm
            slug={slug}
            rule={editing.rule}
            onCancel={() => setEditing(null)}
            onSaved={() => {
              setEditing(null);
              setSaid(t("project.triggers.rules.saved"));
            }}
          />
        )}
      </Drawer>
      <ConfirmDialog
        open={removing !== null}
        title={t("project.triggers.rules.removeQuestion")}
        confirm={t("project.triggers.remove")}
        cancel={t("project.triggers.form.cancel")}
        action={() =>
          write((latest) => replaced(latest, removing!, null, t("project.triggers.gone")))
        }
        onClose={() => setRemoving(null)}
        onDone={() => setSaid(t("project.triggers.rules.removed"))}
      >
        {removing && <p className="mb-2 text-ink">{sentence(removing)}</p>}
        {t("project.triggers.rules.removeExplained")}
      </ConfirmDialog>
    </Card>
  );
}

/** The latest rules with one replaced, or removed (`null`). A rule has no name: it is found by its conditions. */
function replaced(
  latest: ProjectConfigValue,
  rule: StartRule,
  next: StartRule | null,
  gone: string,
): Partial<ProjectConfigValue> {
  const rules = rulesOf(latest);
  const at = rules.findIndex((r) => sameRule(r, rule));
  if (at < 0) throw new Error(gone);
  return { start_rules: rules.flatMap((r, i) => (i === at ? (next ? [next] : []) : [r])) } as Partial<ProjectConfigValue>;
}

function RuleForm({
  slug,
  rule,
  onSaved,
  onCancel,
}: {
  slug: string;
  rule?: StartRule;
  onSaved: () => void;
  onCancel: () => void;
}) {
  const { t } = useMessages();
  const [draft, setDraft] = useState({
    item_type: rule?.item_type ?? "",
    states: rule?.states ?? [],
    labels_all: rule?.labels_all ?? [],
    labels_any: rule?.labels_any ?? [],
  });
  const [tried, setTried] = useState(false);
  const { patch, pending, error } = useProjectConfigPatch(slug);
  const written = ruleOf(draft);
  return (
    <form
      noValidate
      className="space-y-4"
      data-testid="start-rule-form"
      onSubmit={(event) => {
        event.preventDefault();
        setTried(true);
        if (!written) return;
        void patch((latest) =>
          rule
            ? replaced(latest, rule, written, t("project.triggers.gone"))
            : ({ start_rules: [...rulesOf(latest), written] } as Partial<ProjectConfigValue>),
        ).then((saved) => {
          if (saved) onSaved();
        });
      }}
    >
      <Field label={t("project.triggers.rules.itemType")} hint={t("project.triggers.rules.itemTypeHint")}>
        {(props) => (
          <Input
            {...props}
            value={draft.item_type}
            onChange={(e) => setDraft({ ...draft, item_type: e.target.value })}
          />
        )}
      </Field>
      {(
        [
          ["states", "project.triggers.rules.states", "project.triggers.rules.statesHint"],
          ["labels_all", "project.triggers.rules.labelsAll", "project.triggers.rules.labelsHint"],
          ["labels_any", "project.triggers.rules.labelsAny", "project.triggers.rules.labelsHint"],
        ] as const
      ).map(([key, label, hint]) => (
        <Field key={key} label={t(label)} hint={t(hint)}>
          {(props) => (
            <MultiCombobox
              {...props}
              free
              value={draft[key]}
              onChange={(values) => setDraft((now) => ({ ...now, [key]: values }))}
              options={[]}
            />
          )}
        </Field>
      ))}
      {tried && !written && (
        <p role="alert" className="text-sm text-danger-text">
          {t("project.triggers.rules.needOne")}
        </p>
      )}
      {error && <ErrorNote>{error}</ErrorNote>}
      <div className="flex justify-end gap-2">
        <Button onClick={onCancel}>{t("project.triggers.form.cancel")}</Button>
        <Button type="submit" tone="primary" disabled={pending}>
          {t("project.triggers.rules.save")}
        </Button>
      </div>
    </form>
  );
}
