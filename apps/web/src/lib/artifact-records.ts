// SPDX-License-Identifier: Apache-2.0
/**
 * The client of an artifact's records (S97-09b, ADR 0314 §5): a collection's records, one record, its write at the
 * version it was read at, and its deletion. Only the console calls these: a page reaches its records through the
 * console's relay (S97-09d), which calls these functions as the reader, and never holds a token of its own.
 */
import type { ArtifactDataRecord, ArtifactDataRecords, ArtifactDataRecordWrite } from "@tranibor/contracts/api";
import { API_BASE, fileAt, request } from "./api";

const enc = encodeURIComponent;

/** The codes a refused read or write of a record carries, for whoever words the reason. */
export const RECORD_REFUSALS = [
  "unknown_collection",
  "manifest_unreadable",
  "read_only",
  "record_id",
  "record_invalid",
  "record_too_large",
  "too_many_records",
  "too_many_writes",
  "stale_version",
  "records_off",
] as const;
export type RecordRefusal = (typeof RECORD_REFUSALS)[number];

/** The files a collection is exported as (S97-09g, ADR 0314 §8): values only, built from the records. */
export type RecordExportFormat = "csv" | "xlsx";

const exportPath = (id: string, collection: string, format: RecordExportFormat) =>
  `/artifacts/${enc(id)}/record-exports/${enc(collection)}?format=${format}`;

export const artifactRecordsApi = {
  /** One page of a collection's records the reader reads, oldest first, and what they may write. */
  list: (id: string, collection: string, page: { cursor?: string | null; limit?: number } = {}) => {
    const params = new URLSearchParams();
    if (page.cursor) params.set("cursor", page.cursor);
    if (page.limit) params.set("limit", String(page.limit));
    const text = params.toString();
    return request<ArtifactDataRecords>(`/artifacts/${enc(id)}/records/${enc(collection)}${text ? `?${text}` : ""}`);
  },
  /** One record the reader reads. */
  get: (id: string, collection: string, record: string) =>
    request<ArtifactDataRecord>(`/artifacts/${enc(id)}/records/${enc(collection)}/${enc(record)}`),
  /** Creates the record (`version` absent) or replaces it at the version it was read at. */
  put: (id: string, collection: string, record: string, body: ArtifactDataRecordWrite) =>
    request<ArtifactDataRecord>(`/artifacts/${enc(id)}/records/${enc(collection)}/${enc(record)}`, {
      method: "PUT",
      body: JSON.stringify(body),
    }),
  /** Deletes the record at the version it was read at. */
  remove: (id: string, collection: string, record: string, version: number) =>
    request<void>(`/artifacts/${enc(id)}/records/${enc(collection)}/${enc(record)}?version=${version}`, {
      method: "DELETE",
    }),
  /** Where the collection the reader reads is served as a file, for a download link: the console's export. */
  exportUrl: (id: string, collection: string, format: RecordExportFormat = "csv") =>
    `${API_BASE}${exportPath(id, collection, format)}`,
  /** The bytes of that export. */
  exportFile: (id: string, collection: string, format: RecordExportFormat = "csv"): Promise<Blob> =>
    fileAt(exportPath(id, collection, format)),
};
