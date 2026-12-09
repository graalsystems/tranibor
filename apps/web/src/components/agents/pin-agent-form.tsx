// SPDX-License-Identifier: Apache-2.0
"use client";

import { useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Button, ErrorNote, Input, Select } from "@/components/ui";
import { api } from "@/lib/api";
import { useMessages } from "@/lib/i18n";
import type { Agent } from "@/lib/types";

/**
 * The agents a project may pin (ADR 0061): active ones, never a personal agent nor another project's;
 * the project's own come first.
 */
export function pinnableAgents(
  agents: readonly Agent[],
  slug: string,
): Agent[] {
  const pinnable = agents.filter(
    (a) =>
      a.status === "active" &&
      a.scope !== "personal" &&
      !(a.scope === "project" && a.project !== slug),
  );
  const own = (a: Agent) => a.scope === "project" && a.project === slug;
  return [...pinnable.filter(own), ...pinnable.filter((a) => !own(a))];
}

/**
 * Pin a version for a project (S40-02c): follow a channel or hold a revision; its limits and budgets can
 * only be lowered (the API refuses otherwise). On `/p/<slug>/agents/pin`, the pins list's creation page.
 */
export function PinAgentForm({
  projet,
  agents,
  onPinned,
}: {
  projet: string;
  agents: Agent[];
  onPinned?: () => void;
}) {
  const client = useQueryClient();
  const { t } = useMessages();
  const [agent, setAgent] = useState("");
  const [version, setVersion] = useState("");
  const [mode, setMode] = useState<"stable" | "candidate" | "fixed">("stable");
  const [quotidien, setQuotidien] = useState("");
  const [tours, setTours] = useState("");
  const [erreur, setErreur] = useState<string | null>(null);
  const choisi = agents.find((a) => a.slug === agent);
  async function epingler() {
    setErreur(null);
    try {
      await api.pinProjectAgent(projet, agent, {
        ...(mode === "fixed"
          ? { version: Number(version || choisi?.latest_version || 1) }
          : { channel: mode }),
        overrides: {
          ...(quotidien ? { budget: { daily_usd: Number(quotidien) } } : {}),
          ...(tours ? { limits: { max_turns: Number(tours) } } : {}),
        },
      });
      setAgent("");
      setVersion("");
      setMode("stable");
      setQuotidien("");
      setTours("");
      await client.invalidateQueries({ queryKey: ["project-agents", projet] });
      onPinned?.();
    } catch (cause) {
      setErreur(
        cause instanceof Error ? cause.message : t("project.agents.pinRefused"),
      );
    }
  }
  return (
    <form
      className="grid gap-3 md:grid-cols-4"
      onSubmit={(event) => {
        event.preventDefault();
        void epingler();
      }}
    >
      <label className="space-y-1">
        <span className="text-xs text-ink-muted">
          {t("project.agents.agent")}
        </span>
        <Select
          value={agent}
          onChange={(e) => {
            setAgent(e.target.value);
            setVersion("");
          }}
        >
          <option value="">—</option>
          {agents.map((a) => (
            <option key={a.slug} value={a.slug}>
              {a.display_name}
            </option>
          ))}
        </Select>
      </label>
      <label className="space-y-1">
        <span className="text-xs text-ink-muted">
          {t("project.agents.follow")}
        </span>
        <Select
          value={mode}
          onChange={(e) => setMode(e.target.value as typeof mode)}
          disabled={!choisi}
        >
          <option value="stable">{t("project.agents.followProduction")}</option>
          <option value="candidate">{t("project.agents.followTesting")}</option>
          <option value="fixed">{t("project.agents.fixed")}</option>
        </Select>
      </label>
      <label className="space-y-1">
        <span className="text-xs text-ink-muted">
          {t("project.agents.revision")}
        </span>
        <Select
          value={version}
          onChange={(e) => setVersion(e.target.value)}
          disabled={!choisi || mode !== "fixed"}
        >
          {Array.from(
            { length: choisi?.latest_version ?? 0 },
            (_, i) => (choisi?.latest_version ?? 0) - i,
          ).map((v) => (
            <option key={v} value={v}>
              v{v}
            </option>
          ))}
        </Select>
      </label>
      <label className="space-y-1">
        <span className="text-xs text-ink-muted">
          {t("project.agents.dailyBudget")}
        </span>
        <Input
          type="number"
          min={0}
          step="0.5"
          value={quotidien}
          onChange={(e) => setQuotidien(e.target.value)}
        />
      </label>
      <label className="space-y-1">
        <span className="text-xs text-ink-muted">
          {t("project.agents.maxTurns")}
        </span>
        <Input
          type="number"
          min={1}
          value={tours}
          onChange={(e) => setTours(e.target.value)}
        />
      </label>
      <div className="md:col-span-4">
        <Button type="submit" size="sm" disabled={!agent}>
          {t("project.agents.pin")}
        </Button>
      </div>
      {erreur && (
        <div className="md:col-span-4">
          <ErrorNote>{erreur}</ErrorNote>
        </div>
      )}
    </form>
  );
}
