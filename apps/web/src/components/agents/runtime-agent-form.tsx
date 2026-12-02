// SPDX-License-Identifier: Apache-2.0
"use client";

import { useMutation } from "@tanstack/react-query";
import { useState } from "react";
import { slugFromName } from "@/components/agents/builder";
import {
  Alert,
  Badge,
  Button,
  Card,
  Field,
  Input,
  Select,
  Textarea,
} from "@/components/ui";
import { api } from "@/lib/api";
import { useMessages, type MessageKey } from "@/lib/i18n";
import type {
  AgentSpec,
  HostedRuntime,
  HostedSource,
  HostedZipSource,
  PromptRuntime,
  VoiceRuntime,
} from "@/lib/types";

export type RuntimeKind = "prompt" | "voice" | "hosted";

/** The name of each kind, a key of the catalogue (ADR 0241): translated where it is shown. */
export const RUNTIME_LABEL: Record<RuntimeKind, MessageKey> = {
  prompt: "agents.runtimeForm.kind.prompt",
  voice: "agents.runtimeForm.kind.voice",
  hosted: "agents.runtimeForm.kind.hosted",
};

type ZipRuntime = {
  value: HostedZipSource["runtime"];
  label: string;
  entry: string;
  carried: MessageKey;
};

/** The zip runtimes the platform builds (S41-20), each with the entry point it suggests and where a
 * `bundled` zip keeps its dependencies; an operator who takes one away has it refused at publication. */
const PYTHON_3_13: ZipRuntime = {
  value: "python_3_13",
  label: "Python 3.13",
  entry: "python main.py",
  carried: "agents.runtimeForm.carried.python",
};

export const ZIP_RUNTIMES: ZipRuntime[] = [
  PYTHON_3_13,
  {
    value: "python_3_12",
    label: "Python 3.12",
    entry: "python main.py",
    carried: "agents.runtimeForm.carried.python",
  },
  {
    value: "python_3_14",
    label: "Python 3.14",
    entry: "python main.py",
    carried: "agents.runtimeForm.carried.python",
  },
  {
    value: "node_22",
    label: "Node 22",
    entry: "node main.js",
    carried: "agents.runtimeForm.carried.node",
  },
  {
    value: "dotnet_10",
    label: ".NET 10",
    entry: "dotnet Agent.dll",
    carried: "agents.runtimeForm.carried.dotnet",
  },
];

const runtimeOf = (value: HostedZipSource["runtime"]): ZipRuntime =>
  ZIP_RUNTIMES.find((r) => r.value === value) ?? PYTHON_3_13;

const PROTOCOLS = ["responses", "invocations"] as const;
const SLUG = /^[a-z][a-z0-9-]{1,62}$/;
/** The runner's loopback listeners: a container on one of them is refused (ADR 0080). */
const RESERVED_PORTS = new Set([4001, 4002, 4003]);

/** `python main.py --port 8088` → its argv; quotes are not interpreted, as in a Dockerfile's exec form. */
export function argv(text: string): string[] {
  return text.trim().split(/\s+/).filter(Boolean);
}

function whole(text: string, fallback: number): number {
  const value = Math.round(Number(text));
  return Number.isFinite(value) && value > 0 ? value : fallback;
}

/**
 * A prompt, voice or hosted agent (ADR 0080, S41-12): the shapes of Foundry's Agent Service, so that an
 * agent built for it is registered here unchanged. A prompt agent is instructions, a model and tools; a
 * voice agent the same, spoken, through a realtime model; a hosted agent is its own container, from an
 * image the operator's registries allow or from a source zip the platform builds at publication.
 */
export function RuntimeAgentForm({
  org,
  kind,
  onDone,
}: {
  org: string;
  kind: RuntimeKind;
  onDone: (agent: { slug: string }) => void;
}) {
  const { t } = useMessages();
  const [name, setName] = useState("");
  const [slug, setSlug] = useState("");
  const [description, setDescription] = useState("");
  const [instructions, setInstructions] = useState("");
  const [model, setModel] = useState("");
  // prompt
  const [responseFormat, setResponseFormat] =
    useState<NonNullable<PromptRuntime["response_format"]>>("text");
  const [toolChoice, setToolChoice] =
    useState<NonNullable<PromptRuntime["tool_choice"]>>("auto");
  // voice
  const [voice, setVoice] = useState("alloy");
  const [greeting, setGreeting] = useState("");
  const [turnDetection, setTurnDetection] =
    useState<NonNullable<VoiceRuntime["turn_detection"]>>("server_vad");
  const [minutes, setMinutes] = useState("15");
  // hosted
  const [sourceType, setSourceType] = useState<"image" | "zip">("image");
  const [imageRef, setImageRef] = useState("");
  const [zip, setZip] = useState<HostedSource | null>(null);
  const [zipRuntime, setZipRuntime] =
    useState<HostedZipSource["runtime"]>("python_3_13");
  const [entryPoint, setEntryPoint] = useState("python main.py");
  const [resolution, setResolution] =
    useState<NonNullable<HostedZipSource["dependency_resolution"]>>(
      "remote_build",
    );
  const [protocols, setProtocols] = useState<string[]>(["responses"]);
  const [port, setPort] = useState("8088");
  const [readiness, setReadiness] = useState("120");
  const [error, setError] = useState<string | null>(null);

  const upload = useMutation({
    mutationFn: (file: File) => api.uploadHostedSource(org, file),
    onSuccess: (source) => {
      setZip(source);
      setError(null);
      if (source.dependencies == null) setResolution("bundled");
    },
    onError: (cause) => {
      setZip(null);
      setError(
        cause instanceof Error
          ? cause.message
          : t("agents.common.refusedLower"),
      );
    },
  });

  const hostedRuntime = (): HostedRuntime => ({
    kind: "hosted",
    source:
      sourceType === "image"
        ? { type: "image", ref: imageRef.trim() }
        : {
            type: "zip",
            sha256: zip?.sha256 ?? "",
            runtime: zipRuntime,
            entry_point: argv(entryPoint),
            dependency_resolution: resolution,
          },
    protocols: protocols as HostedRuntime["protocols"],
    port: whole(port, 8088),
    readiness_timeout_s: whole(readiness, 120),
  });

  const runtime = (): AgentSpec["runtime"] => {
    if (kind === "prompt")
      return {
        kind: "prompt",
        response_format: responseFormat,
        tool_choice: toolChoice,
      };
    if (kind === "voice")
      return {
        kind: "voice",
        voice: voice.trim() || "alloy",
        greeting: greeting.trim() || null,
        turn_detection: turnDetection,
        max_session_minutes: Math.min(120, whole(minutes, 15)),
      };
    return hostedRuntime();
  };

  const spec = (): AgentSpec => ({
    instructions,
    ...(model.trim() && { model: model.trim() }),
    runtime: runtime(),
  });

  const publish = useMutation({
    mutationFn: (lifecycle: "active" | "draft") =>
      api.createAgent(org, {
        slug,
        kind: "internal",
        display_name: name.trim(),
        description: description.trim() || null,
        spec: spec(),
        lifecycle,
      }),
    onSuccess: (agent) => onDone(agent),
    onError: (cause) =>
      setError(
        cause instanceof Error
          ? cause.message
          : t("agents.common.refusedLower"),
      ),
  });

  const portNumber = whole(port, 8088);
  const missing: string[] = [];
  if (!name.trim() || !SLUG.test(slug))
    missing.push(t("agents.runtimeForm.missing.name"));
  if (kind !== "hosted" && !instructions.trim())
    missing.push(t("agents.runtimeForm.missing.instructions"));
  if (kind === "voice" && !model.trim())
    missing.push(t("agents.runtimeForm.missing.realtime"));
  if (kind === "hosted") {
    if (sourceType === "image" && !imageRef.trim())
      missing.push(t("agents.runtimeForm.missing.image"));
    if (sourceType === "zip" && !zip)
      missing.push(t("agents.runtimeForm.missing.zip"));
    if (sourceType === "zip" && argv(entryPoint).length === 0)
      missing.push(t("agents.runtimeForm.missing.entry"));
    if (protocols.length === 0)
      missing.push(t("agents.runtimeForm.missing.protocol"));
    if (RESERVED_PORTS.has(portNumber))
      missing.push(t("agents.runtimeForm.missing.port"));
  }
  const ready = missing.length === 0;

  return (
    <div className="space-y-4" data-testid="runtime-agent-form">
      <Card
        title={t("agents.runtimeForm.theAgent")}
        action={<Badge tone="accent">{t(RUNTIME_LABEL[kind])}</Badge>}
      >
        <div className="grid max-w-3xl gap-3">
          <Field label={t("agents.common.name")}>
            {(props) => (
              <Input
                {...props}
                value={name}
                onChange={(e) => {
                  setName(e.target.value);
                  setSlug(slugFromName(e.target.value));
                }}
              />
            )}
          </Field>
          <Field
            label={t("agents.runtimeForm.identifier")}
            hint={t("agents.runtimeForm.identifierHint")}
          >
            {(props) => (
              <Input
                {...props}
                value={slug}
                onChange={(e) => setSlug(e.target.value)}
                className="font-mono"
              />
            )}
          </Field>
          <Field label={t("agents.common.description")}>
            {(props) => (
              <Input
                {...props}
                value={description}
                onChange={(e) => setDescription(e.target.value)}
              />
            )}
          </Field>
          <Field
            label={t("agents.definition.instructions")}
            hint={
              kind === "hosted"
                ? t("agents.runtimeForm.instructionsHint")
                : undefined
            }
          >
            {(props) => (
              <Textarea
                {...props}
                rows={5}
                value={instructions}
                onChange={(e) => setInstructions(e.target.value)}
              />
            )}
          </Field>
          <Field
            label={t("agents.builtin.model")}
            hint={
              kind === "voice"
                ? t("agents.runtimeForm.modelVoice")
                : kind === "hosted"
                  ? t("agents.runtimeForm.modelHosted")
                  : t("agents.runtimeForm.modelEmpty")
            }
          >
            {(props) => (
              <Input
                {...props}
                value={model}
                onChange={(e) => setModel(e.target.value)}
                className="font-mono"
                placeholder={
                  kind === "voice"
                    ? "openai/gpt-realtime"
                    : "openai/gpt-4.1-mini"
                }
              />
            )}
          </Field>
        </div>
      </Card>

      {kind === "prompt" && (
        <Card title={t("agents.runtimeForm.howAnswers")}>
          <div className="grid max-w-3xl gap-3 sm:grid-cols-2">
            <Field
              label={t("agents.runtimeForm.answer")}
              hint={t("agents.runtimeForm.answerHint")}
            >
              {(props) => (
                <Select
                  {...props}
                  value={responseFormat}
                  onChange={(e) =>
                    setResponseFormat(e.target.value as typeof responseFormat)
                  }
                >
                  <option value="text">{t("agents.runtimeForm.text")}</option>
                  <option value="json_object">
                    {t("agents.runtimeForm.jsonObject")}
                  </option>
                </Select>
              )}
            </Field>
            <Field label={t("agents.mcpClients.tools")}>
              {(props) => (
                <Select
                  {...props}
                  value={toolChoice}
                  onChange={(e) =>
                    setToolChoice(e.target.value as typeof toolChoice)
                  }
                >
                  <option value="auto">
                    {t("agents.runtimeForm.modelChooses")}
                  </option>
                  <option value="required">
                    {t("agents.runtimeForm.toolEachTurn")}
                  </option>
                  <option value="none">{t("agents.runtimeForm.noTool")}</option>
                </Select>
              )}
            </Field>
          </div>
          <p className="mt-3 text-xs text-ink-muted">
            {t("agents.runtimeForm.promptNote")}
          </p>
        </Card>
      )}

      {kind === "voice" && (
        <Card title={t("agents.runtimeForm.howSpeaks")}>
          <div className="grid max-w-3xl gap-3 sm:grid-cols-2">
            <Field label={t("agents.runtimeForm.voice")}>
              {(props) => (
                <Input
                  {...props}
                  value={voice}
                  onChange={(e) => setVoice(e.target.value)}
                  className="font-mono"
                />
              )}
            </Field>
            <Field
              label={t("agents.composition.turns")}
              hint={t("agents.runtimeForm.turnsHint")}
            >
              {(props) => (
                <Select
                  {...props}
                  value={turnDetection}
                  onChange={(e) =>
                    setTurnDetection(e.target.value as typeof turnDetection)
                  }
                >
                  <option value="server_vad">
                    {t("agents.runtimeForm.silence")}
                  </option>
                  <option value="none">
                    {t("agents.runtimeForm.callerSays")}
                  </option>
                </Select>
              )}
            </Field>
            <Field
              label={t("agents.runtimeForm.greeting")}
              hint={t("agents.runtimeForm.greetingHint")}
            >
              {(props) => (
                <Input
                  {...props}
                  value={greeting}
                  onChange={(e) => setGreeting(e.target.value)}
                />
              )}
            </Field>
            <Field
              label={t("agents.runtimeForm.longest")}
              hint={t("agents.runtimeForm.longestHint")}
            >
              {(props) => (
                <Input
                  {...props}
                  inputMode="numeric"
                  value={minutes}
                  onChange={(e) => setMinutes(e.target.value)}
                />
              )}
            </Field>
          </div>
          <p className="mt-3 text-xs text-ink-muted" data-testid="voice-note">
            {t("agents.runtimeForm.voiceNote")}
          </p>
        </Card>
      )}

      {kind === "hosted" && (
        <Card title={t("agents.runtimeForm.container")}>
          <div className="grid max-w-3xl gap-3">
            <Field label={t("agents.runtimeForm.source")}>
              {(props) => (
                <Select
                  {...props}
                  value={sourceType}
                  onChange={(e) =>
                    setSourceType(e.target.value as "image" | "zip")
                  }
                >
                  <option value="image">
                    {t("agents.runtimeForm.anImage")}
                  </option>
                  <option value="zip">{t("agents.runtimeForm.aZip")}</option>
                </Select>
              )}
            </Field>
            {sourceType === "image" ? (
              <Field
                label={t("agents.runtimeForm.image")}
                hint={t("agents.runtimeForm.imageHint")}
              >
                {(props) => (
                  <Input
                    {...props}
                    value={imageRef}
                    onChange={(e) => setImageRef(e.target.value)}
                    className="font-mono"
                    placeholder="ghcr.io/acme/triager:1.2"
                  />
                )}
              </Field>
            ) : (
              <>
                <Field
                  label={t("agents.runtimeForm.zip")}
                  hint={t("agents.runtimeForm.zipHint")}
                >
                  {(props) => (
                    <input
                      {...props}
                      type="file"
                      accept=".zip,application/zip"
                      className="block text-sm"
                      onChange={(e) => {
                        const file = e.target.files?.[0];
                        if (file) upload.mutate(file);
                      }}
                    />
                  )}
                </Field>
                {upload.isPending && (
                  <p role="status" className="text-xs text-ink-muted">
                    {t("agents.runtimeForm.uploading")}
                  </p>
                )}
                {zip && (
                  <p className="text-xs" data-testid="zip-summary">
                    <span className="font-mono">
                      {zip.sha256.slice(0, 19)}…
                    </span>{" "}
                    ·{" "}
                    {zip.files.length === 1
                      ? t("agents.runtimeForm.filesOne")
                      : t("agents.runtimeForm.filesMany", {
                          count: zip.files.length,
                        })}{" "}
                    ·{" "}
                    {zip.dependencies
                      ? t("agents.runtimeForm.dependenciesIn", {
                          file: zip.dependencies,
                        })
                      : t("agents.runtimeForm.noDependencies")}
                  </p>
                )}
                <div className="grid gap-3 sm:grid-cols-2">
                  <Field label={t("agents.definition.runtime")}>
                    {(props) => (
                      <Select
                        {...props}
                        value={zipRuntime}
                        onChange={(e) => {
                          const next = e.target.value as typeof zipRuntime;
                          // The suggested entry point follows the runtime until it is written over.
                          if (entryPoint === runtimeOf(zipRuntime).entry)
                            setEntryPoint(runtimeOf(next).entry);
                          setZipRuntime(next);
                        }}
                      >
                        {ZIP_RUNTIMES.map((r) => (
                          <option key={r.value} value={r.value}>
                            {r.label}
                          </option>
                        ))}
                      </Select>
                    )}
                  </Field>
                  <Field label={t("agents.runtimeForm.dependencies")}>
                    {(props) => (
                      <Select
                        {...props}
                        value={resolution}
                        onChange={(e) =>
                          setResolution(e.target.value as typeof resolution)
                        }
                      >
                        <option
                          value="remote_build"
                          disabled={zip !== null && zip.dependencies == null}
                        >
                          {t("agents.runtimeForm.remoteBuild")}
                        </option>
                        <option value="bundled">
                          {t("agents.runtimeForm.bundled", {
                            where: t(runtimeOf(zipRuntime).carried),
                          })}
                        </option>
                      </Select>
                    )}
                  </Field>
                </div>
                <Field
                  label={t("agents.runtimeForm.entry")}
                  hint={t("agents.runtimeForm.entryHint")}
                >
                  {(props) => (
                    <Input
                      {...props}
                      value={entryPoint}
                      onChange={(e) => setEntryPoint(e.target.value)}
                      className="font-mono"
                    />
                  )}
                </Field>
              </>
            )}
            <fieldset className="space-y-1">
              <legend className="text-xs text-ink-muted">
                {t("agents.runtimeForm.serves")}
              </legend>
              {PROTOCOLS.map((protocol) => (
                <label
                  key={protocol}
                  className="mr-4 inline-flex items-center gap-1.5 text-sm"
                >
                  <input
                    type="checkbox"
                    checked={protocols.includes(protocol)}
                    onChange={(e) =>
                      setProtocols((current) =>
                        e.target.checked
                          ? [...current, protocol]
                          : current.filter((p) => p !== protocol),
                      )
                    }
                  />
                  <span className="font-mono">POST /{protocol}</span>
                </label>
              ))}
            </fieldset>
            <div className="grid gap-3 sm:grid-cols-2">
              <Field
                label={t("agents.runtimeForm.port")}
                error={
                  RESERVED_PORTS.has(portNumber)
                    ? t("agents.runtimeForm.portReserved")
                    : undefined
                }
              >
                {(props) => (
                  <Input
                    {...props}
                    inputMode="numeric"
                    value={port}
                    onChange={(e) => setPort(e.target.value)}
                  />
                )}
              </Field>
              <Field
                label={t("agents.runtimeForm.ready")}
                hint={t("agents.runtimeForm.readyHint")}
              >
                {(props) => (
                  <Input
                    {...props}
                    inputMode="numeric"
                    value={readiness}
                    onChange={(e) => setReadiness(e.target.value)}
                  />
                )}
              </Field>
            </div>
            <p className="text-xs text-ink-muted" data-testid="hosted-note">
              {t("agents.runtimeForm.hostedNote")}
              {sourceType === "zip" &&
                t("agents.runtimeForm.builtAtPublication")}
            </p>
          </div>
        </Card>
      )}

      <div className="flex flex-wrap items-center gap-3">
        <Button
          tone="primary"
          disabled={!ready || publish.isPending || upload.isPending}
          onClick={() => publish.mutate("active")}
        >
          {t("agents.runtimeForm.publish")}
        </Button>
        <Button
          disabled={!ready || publish.isPending || upload.isPending}
          onClick={() => publish.mutate("draft")}
        >
          {t("agents.runtimeForm.saveDraft")}
        </Button>
        {!ready && (
          <span className="text-xs text-ink-muted" data-testid="missing">
            {t("agents.runtimeForm.stillNeeded", {
              missing: missing.join(", "),
            })}
          </span>
        )}
      </div>
      {error && (
        <Alert tone="danger" title={t("agents.common.refused")}>
          {error}
        </Alert>
      )}
    </div>
  );
}
