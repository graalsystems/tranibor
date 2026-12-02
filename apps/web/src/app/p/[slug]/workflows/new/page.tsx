// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { use, useState } from "react";
import { Button, Card, ErrorNote, Field, Input, Select } from "@/components/ui";
import { rename } from "@/components/workflows/rename";
import { ApiError, api } from "@/lib/api";
import { workflowNameError } from "@/lib/workflow-name";
import { rich } from "@/components/project/rich";
import { useMessages } from "@/lib/i18n";

/**
 * One more workflow in the project, from a template: it is born active, next to the others, and
 * receives a request only if the request names it or a routing rule sends it there.
 *
 * The PUT by name publishes the next version of a workflow that already exists: naming a new workflow
 * "onboarding" replaced the active onboarding with the template, without a word (second pass of 8 Oct,
 * S23-06). The name is checked while typing; the API, for its part, refuses to create a taken name (`create_only`,
 * #336): two creations in the same second no longer overwrite each other.
 */
export default function NewWorkflowPage({
  params,
}: {
  params: Promise<{ slug: string }>;
}) {
  const { slug } = use(params);
  const router = useRouter();
  const client = useQueryClient();
  const { t } = useMessages();
  const templates = useQuery({
    queryKey: ["workflow-templates"],
    queryFn: () => api.workflowTemplates(),
  });
  // `?template=default-request&default=1`: the readiness fix of a project whose workflow asks for a
  // repository it does not have (ADR 0110 §4) — one gesture publishes the other workflow and makes it the default.
  const search = useSearchParams();
  const asked = search.get("template") ?? "";
  const [nom, setNom] = useState(asked);
  const [gabarit, setGabarit] = useState(asked);
  const [makeDefault, setMakeDefault] = useState(search.get("default") === "1");
  const [erreur, setErreur] = useState<string | null>(null);
  const [envoi, setEnvoi] = useState(false);
  const choisi = templates.data?.find(
    (template) => template.name === (gabarit || templates.data?.[0]?.name),
  );
  const existants = useQuery({
    queryKey: ["workflows", slug],
    queryFn: () => api.workflows(slug),
  });
  const nameError = workflowNameError(nom);
  const validName = nameError === undefined;
  const pris = existants.data?.some((w) => w.name === nom) ?? false;

  async function publish() {
    if (!choisi || !validName || pris) return;
    setEnvoi(true);
    setErreur(null);
    try {
      await api.createWorkflow(slug, nom, rename(choisi.yaml, nom));
      if (makeDefault) {
        const routing = await api.workflowRouting(slug);
        await api.putWorkflowRouting(slug, { ...routing, default: nom });
        await client.invalidateQueries({ queryKey: ["readiness", slug] });
      }
      await client.invalidateQueries({ queryKey: ["workflows", slug] });
      // Born on the map (ADR 0112 §5): the YAML stays one tab away, never the only way.
      router.push(`/p/${slug}/workflows/${encodeURIComponent(nom)}?view=list`);
    } catch (cause) {
      // Created elsewhere in the meantime: the re-read list says so, under the name, with the link to it.
      if (cause instanceof ApiError && cause.status === 409)
        await existants.refetch();
      else
        setErreur(
          cause instanceof Error
            ? cause.message
            : t("project.newWorkflow.refused"),
        );
    } finally {
      setEnvoi(false);
    }
  }

  return (
    <Card title={t("project.newWorkflow.title")}>
      <div className="max-w-xl space-y-4">
        <Field
          label={t("project.newWorkflow.name")}
          hint={
            nom && (!validName || pris)
              ? undefined
              : t("project.newWorkflow.nameHint")
          }
          error={
            nom && !validName
              ? nameError
              : pris
                ? t("project.newWorkflow.taken", { name: nom })
                : undefined
          }
        >
          {(props) => (
            <Input
              {...props}
              value={nom}
              onChange={(event) => setNom(event.target.value)}
            />
          )}
        </Field>
        <Field label={t("project.newWorkflow.startFrom")}>
          {(props) => (
            <Select
              {...props}
              value={gabarit || choisi?.name || ""}
              onChange={(event) => setGabarit(event.target.value)}
            >
              {templates.data?.map((template) => (
                <option key={template.name} value={template.name}>
                  {template.name}
                  {template.description ? ` — ${template.description}` : ""}
                </option>
              ))}
            </Select>
          )}
        </Field>
        {pris && (
          <p className="text-sm">
            {rich(t("project.newWorkflow.openTaken"), {
              open: (
                <Link href={`/p/${slug}/workflows/${encodeURIComponent(nom)}`}>
                  {t("project.newWorkflow.open", { name: nom })}
                </Link>
              ),
            })}
          </p>
        )}
        <label className="flex items-center gap-2 text-sm">
          <input
            type="checkbox"
            checked={makeDefault}
            onChange={(event) => setMakeDefault(event.target.checked)}
          />
          {t("project.newWorkflow.makeDefault")}
        </label>
        {erreur && <ErrorNote>{erreur}</ErrorNote>}
        <Button
          tone="accent"
          onClick={publish}
          disabled={!validName || !choisi || envoi || pris || !existants.data}
        >
          {t("project.newWorkflow.publish", {
            name: nom || t("project.newWorkflow.theWorkflow"),
          })}
        </Button>
      </div>
    </Card>
  );
}
