// SPDX-License-Identifier: Apache-2.0
/** The words the Library › Models list and the model's page share: a data class and a modality, in words. */
import type { Translate } from "@/lib/next-step";
import type { MessageKey } from "@/lib/i18n";
import type { DataClass } from "@/lib/types";
import type { MODALITIES } from "@/lib/library-models";

export const CLASS_LABEL: Record<DataClass, MessageKey> = {
  public: "partsB.libraryModels.class.public",
  internal: "partsB.libraryModels.class.internal",
  secret: "partsB.libraryModels.class.secret",
};

const MODALITY_LABEL: Record<(typeof MODALITIES)[number], MessageKey> = {
  text: "partsB.libraryModels.modality.text",
  image: "partsB.libraryModels.modality.image",
  audio: "partsB.libraryModels.modality.audio",
  video: "partsB.libraryModels.modality.video",
  file: "partsB.libraryModels.modality.file",
};

/** A modality in words; one the console has no word for is shown as the gateway states it. */
export function modalityWord(t: Translate, kind: string): string {
  const key = MODALITY_LABEL[kind as keyof typeof MODALITY_LABEL];
  return key ? t(key) : kind;
}

const USAGE_LABEL: Record<string, MessageKey> = {
  agent: "partsB.libraryModels.usage.agent",
  embed: "partsB.libraryModels.usage.embed",
  distill: "partsB.libraryModels.usage.distill",
  eval: "partsB.libraryModels.usage.eval",
  decide: "partsB.libraryModels.usage.decide",
  ocr: "partsB.libraryModels.usage.ocr",
  rerank: "partsB.libraryModels.usage.rerank",
};

/** What a model is enabled for, in words; a usage the console has no word for is shown as the API states it. */
export function usageWord(t: Translate, usage: string): string {
  const key = USAGE_LABEL[usage];
  return key ? t(key) : usage;
}
