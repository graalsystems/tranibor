// SPDX-License-Identifier: Apache-2.0
"use client";

import dynamic from "next/dynamic";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useState } from "react";
import { slugFromName } from "@/components/agents/builder";
import { creatableScopes, makeScopes } from "@/components/agents/registry";
import { useQuery } from "@tanstack/react-query";
import { useSession } from "@/lib/session";
import { api, ApiError } from "@/lib/api";
import type { AgentDraft } from "@/lib/types";
import {
  Alert,
  Breadcrumbs,
  Button,
  Card,
  Empty,
  ErrorNote,
  Input,
  Textarea,
  buttonClasses,
} from "@/components/ui";
import { OrgPageHeader } from "@/components/org-page-header";
import { TemplateGallery } from "@/components/agents/template-gallery";
import type { AgentTemplate } from "@/lib/agent-templates";
import { useMessages } from "@/lib/i18n";

// The builder is the heaviest form of the console: the first step does not need it (S32-01).
const AgentBuilder = dynamic(
  () => import("@/components/agents/builder").then((m) => m.AgentBuilder),
  {
    loading: () => <BuilderLoading />,
  },
);

function BuilderLoading() {
  const { t } = useMessages();
  return (
    <p className="text-sm text-ink-muted">
      {t("agents.newAgent.loadingBuilder")}
    </p>
  );
}

const MIN_DESCRIPTION = 10;
/** The 409's code when the organisation has no `agent-drafter` agent (finding #2703). */
const NO_DRAFTER = "draft_no_drafter";

/**
 * A new agent, on a full page (S39-05). Step 1 asks for two things only — a name and what the agent
 * should do. Step 2 is the builder, with its advanced sections folded, a "Save as draft" next to
 * "Create and activate", and the trial and the costs in a side panel. The step is in the address
 * (`?step=configure`), so the browser's Back goes to the first one.
 */
function NewAgent() {
  const { t } = useMessages();
  const router = useRouter();
  const search = useSearchParams();
  const step = search.get("step") === "configure" ? "configure" : "describe";
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  // The values that step 2 starts from, taken when one leaves step 1.
  const [initial, setInitial] = useState<{
    display_name: string;
    slug: string;
    description: string;
  } | null>(null);
  // What a draft adds to step 2: its spec, its Try it sample and what the platform changed in it.
  const [start, setStart] = useState<AgentDraft["spec"]>({});
  const [sample, setSample] = useState<AgentDraft["sample"] | undefined>(
    undefined,
  );
  const [notes, setNotes] = useState<string[]>([]);
  const [drafting, setDrafting] = useState(false);
  const [draftError, setDraftError] = useState<string | null>(null);
  // The organisation has no `agent-drafter` (finding #2703): a plugin to install, not a gateway failure.
  const [noDrafter, setNoDrafter] = useState(false);
  const { org, me } = useSession();
  // `?scope=project&project=dev`: the project page's "New project agent" says where it starts.
  const wantedScope = search.get("scope");
  const wantedProject = search.get("project");
  const projects = useQuery({
    queryKey: ["projects", org],
    queryFn: () => api.projects(org),
    enabled: !!me && !!org,
    retry: false,
  });
  const allProjects = (projects.data?.items ?? []).map((p) => p.slug);
  const configureUrl = `/agents/new?step=configure${wantedScope ? `&scope=${wantedScope}` : ""}${wantedProject ? `&project=${wantedProject}` : ""}`;
  const creatable = me ? creatableScopes(me.memberships ?? [], org) : null;
  const scopes = creatable
    ? {
        options: makeScopes(creatable, allProjects),
        projects: creatable.org ? allProjects : creatable.projects,
      }
    : undefined;
  const ready =
    name.trim().length > 0 && description.trim().length >= MIN_DESCRIPTION;

  function toConfigure() {
    setInitial({
      display_name: name.trim(),
      slug: slugFromName(name),
      description: description.trim(),
    });
    setStart({});
    setSample(undefined);
    setNotes([]);
    router.push(configureUrl);
  }

  /** A template opens the builder pre-filled; nothing is saved. */
  function fromTemplate(template: AgentTemplate) {
    setInitial({ display_name: template.display_name, slug: slugFromName(template.display_name), description: template.description });
    setStart(template.spec);
    setSample(undefined);
    setNotes([]);
    router.push(configureUrl);
  }

  /** One model call; nothing is saved. The form opens pre-filled and a person reviews it. */
  async function draftIt() {
    setDraftError(null);
    setNoDrafter(false);
    setDrafting(true);
    try {
      const draft = await api.draftAgent(org, {
        display_name: name.trim(),
        description: description.trim(),
      });
      setInitial({
        display_name: draft.display_name,
        slug: draft.slug,
        description: draft.description,
      });
      setStart(draft.spec);
      setSample(draft.sample);
      setNotes(draft.notes ?? []);
      router.push(configureUrl);
    } catch (cause) {
      if (cause instanceof ApiError && cause.problem.code === NO_DRAFTER) {
        setNoDrafter(true);
        return;
      }
      setDraftError(
        cause instanceof ApiError && cause.status === 429
          ? t("agents.newAgent.tooMany")
          : t("agents.newAgent.draftFailed", {
              error:
                cause instanceof Error
                  ? cause.message
                  : t("agents.newAgent.unknownError"),
            }),
      );
    } finally {
      setDrafting(false);
    }
  }

  return (
    <div className="space-y-6">
      <Breadcrumbs
        steps={[
          { href: "/agents", label: t("agents.page.title") },
          { label: t("agents.newAgent.title") },
        ]}
      />
      <OrgPageHeader
        title={t("agents.newAgent.title")}
        description={
          step === "describe"
            ? t("agents.newAgent.describeLead")
            : t("agents.newAgent.configureLead")
        }
      />

      {step === "describe" || !initial ? (
        <>
        <Card
          title={t("agents.newAgent.describe")}
          className="max-w-3xl"
          data-testid="step-describe"
        >
          <form
            className="space-y-4"
            onSubmit={(event) => {
              event.preventDefault();
              if (ready) toConfigure();
            }}
          >
            <label className="block space-y-1">
              <span className="text-xs text-ink-muted">
                {t("agents.common.name")}
              </span>
              <Input
                value={name}
                onChange={(e) => setName(e.target.value)}
                placeholder={t("agents.newAgent.namePlaceholder")}
              />
            </label>
            <div className="space-y-1">
              <label
                htmlFor="agent-description"
                className="block text-xs text-ink-muted"
              >
                {t("agents.newAgent.whatShouldItDo")}
              </label>
              <Textarea
                id="agent-description"
                rows={5}
                maxLength={4000}
                value={description}
                onChange={(e) => setDescription(e.target.value)}
                placeholder={t("agents.newAgent.descriptionPlaceholder")}
              />
              <p className="text-xs text-ink-muted">
                {t("agents.newAgent.minChars", { min: MIN_DESCRIPTION })}
              </p>
            </div>
            <div className="flex flex-wrap items-center gap-3">
              <Button
                type="button"
                tone="primary"
                disabled={!ready || drafting || !org || noDrafter}
                onClick={() => void draftIt()}
              >
                {drafting
                  ? t("agents.newAgent.drafting")
                  : t("agents.newAgent.draftIt")}
              </Button>
              <Button type="submit" disabled={!ready || drafting}>
                {t("agents.newAgent.blank")}
              </Button>
              <Link
                href="/agents?catalogue=1"
                className={buttonClasses("ghost")}
              >
                {t("agents.newAgent.orCatalogue")}
              </Link>
              <Link
                href="/agents/new/remote"
                className={buttonClasses("ghost")}
              >
                {t("agents.newAgent.orRemote")}
              </Link>
              <Link
                href="/agents/new/runtime?kind=prompt"
                className={buttonClasses("ghost")}
              >
                {t("agents.newAgent.orPrompt")}
              </Link>
              <Link
                href="/agents/new/runtime?kind=voice"
                className={buttonClasses("ghost")}
              >
                {t("agents.newAgent.orVoice")}
              </Link>
              <Link
                href="/agents/new/runtime?kind=hosted"
                className={buttonClasses("ghost")}
              >
                {t("agents.newAgent.orHosted")}
              </Link>
            </div>
            {drafting && (
              <p role="status" className="text-sm text-ink-muted">
                {t("agents.newAgent.draftingNote")}
              </p>
            )}
            {draftError && <ErrorNote>{draftError}</ErrorNote>}
            {noDrafter && (
              <ErrorNote>
                <span data-testid="draft-no-drafter">
                  {t("agents.newAgent.noDrafter")}{" "}
                  <Link href="/library/plugins" className="underline">
                    {t("agents.newAgent.noDrafterLink")}
                  </Link>
                </span>
              </ErrorNote>
            )}
          </form>
        </Card>
        <TemplateGallery org={org} onPick={fromTemplate} />
        </>
      ) : org ? (
        <>
          {notes.length > 0 && (
            <Alert tone="warn" title={t("agents.newAgent.changed")}>
              <ul className="list-disc pl-5">
                {notes.map((note) => (
                  <li key={note}>{note}</li>
                ))}
              </ul>
            </Alert>
          )}
          <AgentBuilder
            org={org}
            mode={{ kind: "create" }}
            start={start}
            initial={{
              ...initial,
              scope: wantedScope ?? undefined,
              project: wantedProject ?? undefined,
            }}
            scopes={scopes}
            initialSample={sample}
            onBack={() => router.back()}
            onCreated={(agent) => router.push(`/agents/${agent.slug}`)}
          />
        </>
      ) : (
        <Empty>{t("agents.common.readingSession")}</Empty>
      )}
    </div>
  );
}

export default function NewAgentPage() {
  const { t } = useMessages();
  return (
    <Suspense fallback={<Empty>{t("agents.common.loading")}</Empty>}>
      <NewAgent />
    </Suspense>
  );
}
