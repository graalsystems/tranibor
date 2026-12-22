// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { useState } from "react";
import { richMessage } from "@/components/admin/rich-message";
import {
  egressFlag,
  useEgressGuard,
} from "@/components/egress/egress-provider";
import { GATEWAY_HREF } from "@/lib/egress";
import { OutpostConnectorFields } from "@/components/outposts/connector-fields";
import { RefusalNote } from "@/components/outposts/refusal";
import { ProcedurePanel } from "@/components/procedures/procedure-panel";
import {
  SchemaForm,
  missingFields,
  withoutFields,
  type JsonSchema,
} from "@/components/schema-form";
import {
  EMPTY_DRAFT,
  SecretField,
  bodyOfDrafts,
  problemOfDraft,
  type SecretDraft,
} from "@/components/secret-field";
import { Button, Card, ErrorNote, Input, Select } from "@/components/ui";
import { api } from "@/lib/api";
import { isOrgDeclarable, kindLabel } from "@/lib/connector-kinds";
import { dataHandlingProblems } from "@/lib/data-handling";
import { useMessages } from "@/lib/i18n";
import { installedConnectorHref } from "@/lib/installed-connectors";
import {
  OUTPOST_CONNECTOR_TYPE,
  outpostConfigProblems,
  refusalOf,
  type OutpostRefusal,
} from "@/lib/outposts";
import { connectorTarget, presetOfMcpUrl } from "@/lib/procedures";

/** The backend type of a `web_search` connector, which gives its `data_handling` a structured editor (S40-01j). */
export const webSearchType = (kind: string, type: string) =>
  kind === "web_search" ? type : undefined;

/** The API's rule for a connector's name (`OrgConnectorCreate.name`): checked here, so it is said, not a bare 422. */
const CONNECTOR_NAME = /^[a-z][a-z0-9-]{1,62}$/;

/** Declare an instance: its type (those that expose operations first), its configuration, its secrets. */
export function DeclareInstance({ org }: { org: string }) {
  const client = useQueryClient();
  const router = useRouter();
  const { t } = useMessages();
  const guard = useEgressGuard();
  const types = useQuery({
    queryKey: ["connector-types"],
    queryFn: () => api.connectorTypes(),
  });
  const [nom, setNom] = useState("");
  const [description, setDescription] = useState("");
  // `?type=documents/sharepoint` preselects the type (the knowledge form links here).
  const [choix, setChoix] = useState(useSearchParams().get("type") ?? "");
  const [config, setConfig] = useState<Record<string, unknown>>({});
  const [secrets, setSecrets] = useState<Record<string, SecretDraft>>({});
  const [erreur, setErreur] = useState<string | null>(null);
  const [refused, setRefused] = useState<OutpostRefusal | null>(null);
  // A project's delivery tools are set in the project: they are not declared here.
  // The organisation's own model gateway is the one exception (S44-04).
  const candidats = (types.data ?? []).filter((ct) =>
    isOrgDeclarable(ct.kind, ct.type),
  );
  const families = [
    {
      titre: t("admin.connectors.business"),
      types: candidats.filter(
        (ct) => ct.kind !== "mcp" && ct.kind !== "gateway",
      ),
    },
    {
      titre: t("admin.connectors.mcp"),
      types: candidats.filter((ct) => ct.kind === "mcp"),
    },
    {
      titre: t("admin.connectors.modelGateway"),
      types: candidats.filter((ct) => ct.kind === "gateway"),
    },
  ].filter((famille) => famille.types.length > 0);
  const type = candidats.find((ct) => `${ct.kind}/${ct.type}` === choix);
  const schema = (type?.config_schema ?? {
    type: "object",
    properties: {},
  }) as JsonSchema;
  const illisibles = Object.values(secrets).filter(
    (draft) => problemOfDraft(draft) !== null,
  );
  const nameInvalid = nom !== "" && !CONNECTOR_NAME.test(nom);
  // A connector through the gateway needs one to go through (ADR 0105).
  const viaGateway = type?.type === "mcp-gateway";
  const gateway = useQuery({
    queryKey: ["mcp-gateway", org],
    queryFn: () => api.mcpGateway(org),
    enabled: viaGateway,
  });
  const noGateway =
    viaGateway &&
    (!gateway.data ||
      !gateway.data.gateway ||
      gateway.data.gateway.mode === "off");
  // A connector at an outpost (ADR 0149): its outpost and its alias are chosen, never typed as an address.
  const atOutpost = type?.type === OUTPOST_CONNECTOR_TYPE;
  async function declareInstance() {
    if (!type) return;
    setErreur(null);
    setRefused(null);
    try {
      await guard(
        (allow) =>
          api.createOrgConnector(org, {
            name: nom,
            type: type.type,
            kind: type.kind,
            config,
            ...(description.trim() ? { description: description.trim() } : {}),
            // A connector at an outpost carries no secret, not even an empty one: its credential is the outpost's.
            ...(atOutpost ? {} : bodyOfDrafts(secrets)),
            ...egressFlag(allow),
          }),
        {
          gesture: t("admin.connectors.declareGesture", {
            type: type.type,
            name: nom,
          }),
          origin: `org-connector:${nom}`,
          reason: `the ${type.type} connector ${nom}`,
        },
      );
      const declared = nom;
      setNom("");
      setDescription("");
      setChoix("");
      setConfig({});
      setSecrets({});
      await client.invalidateQueries({ queryKey: ["org-connectors", org] });
      if (atOutpost)
        await client.invalidateQueries({ queryKey: ["outposts", org] });
      // The new connector's own page: its settings, its tools to discover (OR-1204-22).
      router.push(installedConnectorHref(declared));
    } catch (cause) {
      // The declaration's refusals, as the API gives them: a 422 on the field it names, a 409 with its
      // code and the outpost's own words.
      if (atOutpost) setRefused(refusalOf(cause));
      else
        setErreur(
          cause instanceof Error
            ? cause.message
            : t("admin.policyCeiling.refused"),
        );
    }
  }
  return (
    <Card title={t("admin.connectors.declareTitle")} id="declare">
      {candidats.length === 0 ? (
        <p className="text-sm text-ink-muted">
          {richMessage(t("admin.connectors.noType"), { mcp: <code>mcp</code> })}
        </p>
      ) : (
        <form
          className="space-y-3 text-sm"
          onSubmit={(event) => {
            event.preventDefault();
            void declareInstance();
          }}
        >
          <div className="grid gap-3 md:grid-cols-2">
            <label className="space-y-1">
              <span className="text-xs text-ink-muted">
                {t("admin.groups.name")}
              </span>
              <Input
                className="w-full"
                value={nom}
                onChange={(e) => setNom(e.target.value)}
                placeholder="entra-acme"
                aria-invalid={nameInvalid}
                aria-describedby="declare-connector-name-rule"
              />
              <span
                id="declare-connector-name-rule"
                className={
                  nameInvalid ? "text-xs text-danger-text" : "text-xs text-ink-muted"
                }
              >
                {t("admin.connectors.nameRule")}
              </span>
            </label>
            <label className="space-y-1">
              <span className="text-xs text-ink-muted">
                {t("admin.connectors.type")}
              </span>
              <Select
                className="w-full"
                value={choix}
                onChange={(e) => {
                  setChoix(e.target.value);
                  setConfig({});
                  setSecrets({});
                  setRefused(null);
                }}
              >
                <option value="">—</option>
                {families.map((famille) => (
                  <optgroup key={famille.titre} label={famille.titre}>
                    {famille.types.map((ct) => (
                      <option
                        key={`${ct.kind}/${ct.type}`}
                        value={`${ct.kind}/${ct.type}`}
                      >
                        {ct.display} — {kindLabel(ct.kind)}
                      </option>
                    ))}
                  </optgroup>
                ))}
              </Select>
            </label>
          </div>
          <label className="block space-y-1">
            <span className="text-xs text-ink-muted">
              {t("admin.connectors.detail.description")}
            </span>
            <Input
              className="w-full"
              value={description}
              maxLength={500}
              onChange={(e) => setDescription(e.target.value)}
              placeholder={t("admin.connectors.detail.descriptionPlaceholder")}
            />
          </label>
          {type && (
            <div className="flex items-center gap-2">
              <ProcedurePanel
                target={connectorTarget(type.kind, type.type)}
                preset={
                  type.kind === "mcp" ? presetOfMcpUrl(config.url) : undefined
                }
              />
            </div>
          )}
          {type &&
            (atOutpost ? (
              <OutpostConnectorFields
                org={org}
                schema={schema}
                value={config}
                onChange={(next) => {
                  setRefused(null);
                  setConfig(next);
                }}
                errors={refused?.fields}
              />
            ) : (
              <SchemaForm
                schema={withoutFields(schema, type.secret_fields ?? [])}
                value={config}
                onChange={setConfig}
                connectorType={webSearchType(type.kind, type.type)}
              />
            ))}
          {/* No secret at an outpost: its credential is the outpost's, in its policy file (ADR 0147 §7). */}
          {(atOutpost ? [] : (type?.secret_fields ?? [])).map((field) => (
            <SecretField
              key={field}
              field={field}
              draft={secrets[field] ?? EMPTY_DRAFT}
              hint={schema.properties?.[field]}
              onChange={(draft) => setSecrets({ ...secrets, [field]: draft })}
            />
          ))}
          {noGateway && !gateway.isPending && (
            <ErrorNote>
              {richMessage(t("admin.connectors.gatewayFirst"), {
                link: (
                  <Link href={GATEWAY_HREF} className="underline">
                    {t("admin.egress.gatewayLink")}
                  </Link>
                ),
              })}
            </ErrorNote>
          )}
          {erreur && <ErrorNote>{erreur}</ErrorNote>}
          {refused && !refused.fields && <RefusalNote refusal={refused} />}
          <Button
            type="submit"
            tone="accent"
            disabled={
              noGateway ||
              (atOutpost &&
                Object.keys(outpostConfigProblems(config, schema)).length >
                  0) ||
              !nom ||
              nameInvalid ||
              !type ||
              missingFields(schema, config).length > 0 ||
              illisibles.length > 0 ||
              dataHandlingProblems(type.type, config.data_handling).length > 0
            }
          >
            {t("admin.accounts.declare")}
          </Button>
        </form>
      )}
    </Card>
  );
}
