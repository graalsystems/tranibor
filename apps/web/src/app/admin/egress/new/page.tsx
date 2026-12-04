// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useState, type FormEvent } from "react";
import {
  EgressRuleFields,
  type RuleValues,
} from "@/components/egress/egress-rule-fields";
import {
  Alert,
  Button,
  buttonClasses,
  Card,
  Empty,
  ErrorNote,
  Field,
  Textarea,
} from "@/components/ui";
import { api } from "@/lib/api";
import { egressPrefill, parsePorts } from "@/lib/egress";
import { useMessages } from "@/lib/i18n";
import { parseHosts } from "@/lib/network";
import { useSession } from "@/lib/session";

/**
 * Open one host or several (OR-1204-16, rule A of ADR 0265): the list's Create button leads here.
 * An administrator opens them at once (`createOrgEgressRule`); anyone else sends a request that waits
 * in the administrators' inbox. A link may fill the form in (`?host=a,b&reason=…&used_by=api&ports=443`),
 * so a page that finds a host missing sends the person here with it written.
 */
export default function NewEgressRulePage() {
  const { t } = useMessages();
  return (
    <Suspense fallback={<Empty>{t("admin.egress.reading")}</Empty>}>
      <NewEgressRule />
    </Suspense>
  );
}

function NewEgressRule() {
  const { org } = useSession();
  const { t } = useMessages();
  const router = useRouter();
  const client = useQueryClient();
  const params = useSearchParams();
  // Read once: the form's first values; a later change of the URL keeps what the person typed.
  const [prefill] = useState(() => egressPrefill(params));
  const overview = useQuery({
    queryKey: ["egress", org],
    queryFn: () => api.orgEgress(org),
    enabled: !!org,
  });
  const canDecide = !!overview.data?.can_decide;
  const [hosts, setHosts] = useState(prefill.hosts);
  const [values, setValues] = useState<RuleValues>({
    ports: prefill.ports,
    usedBy: prefill.usedBy,
    reason: prefill.reason,
  });
  const [problems, setProblems] = useState<string[]>([]);
  const [notice, setNotice] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function submit(event: FormEvent) {
    event.preventDefault();
    setNotice(null);
    const parsedHosts = parseHosts(hosts);
    const parsedPorts = parsePorts(values.ports);
    const found = [...parsedHosts.problems, ...parsedPorts.problems];
    if (parsedHosts.hosts.length === 0 && parsedHosts.problems.length === 0)
      found.push(t("admin.egress.noHost"));
    if (parsedPorts.ports.length === 0 && parsedPorts.problems.length === 0)
      found.push(t("admin.egress.noPort"));
    if (values.usedBy.length === 0) found.push(t("admin.egress.noFamily"));
    setProblems(found);
    if (found.length > 0) return;
    setBusy(true);
    const failed: { host: string; reason: string }[] = [];
    const done: string[] = [];
    for (const host of parsedHosts.hosts) {
      const body = {
        host,
        ports: parsedPorts.ports,
        used_by: values.usedBy,
        reason: values.reason.trim(),
      };
      try {
        await (canDecide
          ? api.createOrgEgressRule(org, body)
          : api.requestOrgEgress(org, body));
        done.push(host);
      } catch (cause) {
        failed.push({
          host,
          reason: cause instanceof Error ? cause.message : String(cause),
        });
      }
    }
    setBusy(false);
    await client.invalidateQueries({ queryKey: ["egress", org] });
    if (failed.length > 0) {
      setHosts(failed.map((f) => f.host).join("\n"));
      setProblems(
        failed.map((f) =>
          t("admin.egress.partial", { failed: f.host, reason: f.reason }),
        ),
      );
      return;
    }
    if (canDecide) router.push("/admin/egress");
    else {
      setHosts("");
      setNotice(t("admin.egress.requestSent", { hosts: done.join(", ") }));
    }
  }

  return (
    <Card title={t("admin.egress.newTitle")}>
      <form
        className="max-w-2xl space-y-4"
        onSubmit={(event) => void submit(event)}
        data-testid="egress-new"
      >
        <p className="text-sm text-ink-muted">
          {t("admin.egress.newIntro", { org })}
        </p>
        {prefill.prefilled && (
          <Alert tone="info">{t("admin.egress.prefilled")}</Alert>
        )}
        <Field
          label={t("admin.egress.hostsField")}
          hint={t("admin.egress.hostsHint")}
        >
          {(props) => (
            <Textarea
              {...props}
              rows={3}
              value={hosts}
              onChange={(event) => setHosts(event.target.value)}
              data-verbatim
            />
          )}
        </Field>
        <EgressRuleFields values={values} onChange={setValues} />
        {problems.length > 0 && (
          <ErrorNote>
            <ul className="space-y-1">
              {problems.map((problem) => (
                <li key={problem}>{problem}</li>
              ))}
            </ul>
          </ErrorNote>
        )}
        {notice && <Alert tone="ok">{notice}</Alert>}
        <div className="flex flex-wrap gap-2">
          <Button
            type="submit"
            tone="primary"
            disabled={busy || overview.isPending}
          >
            {canDecide
              ? t("admin.egress.submitAllow")
              : t("admin.egress.submitRequest")}
          </Button>
          <Link href="/admin/egress" className={buttonClasses("secondary", "md")}>
            {t("admin.egress.cancel")}
          </Link>
        </div>
      </form>
    </Card>
  );
}

