/** A page of a list, as the server answers one (ADR 0206): the rows, and whether more follow. */
export function pageOf<T>(items: T[], next: string | null = null): { items: T[]; meta: { has_more: boolean; next_cursor: string | null } } {
  return { items, meta: { has_more: next !== null, next_cursor: next } };
}

/** What the server does with `kind`, `type` and `q` on the connectors list: the mock answers like it. */
export function byFilters<T extends { name?: string; kind?: string; type?: string }>(rows: T[]) {
  return async (_org: string, params: { kind?: string; type?: string; q?: string } = {}) =>
    pageOf(
      rows.filter(
        (row) =>
          (!params.kind || row.kind === params.kind) &&
          (!params.type || row.type === params.type) &&
          (!params.q || (row.name ?? "").toLowerCase().includes(params.q.toLowerCase())),
      ),
    );
}

/**
 * What the server does on `listKnowledgeDocuments` (ADR 0206): `q` on the title or the file name, any case,
 * `status` among the states, then a page cut by position. The mock answers like it, so a test of the
 * console sees only what the server would send.
 */
export function documentsServer<T extends { title: string; filename: string; status: string }>(documents: T[]) {
  return async (_org: string, _slug: string, params: { q?: string; status?: string[]; cursor?: string; limit?: number } = {}) => {
    const needle = params.q?.toLowerCase();
    const kept = documents.filter(
      (doc) =>
        (!needle || doc.title.toLowerCase().includes(needle) || doc.filename.toLowerCase().includes(needle)) &&
        (!params.status || params.status.includes(doc.status)),
    );
    const start = Number(params.cursor ?? 0);
    const end = start + (params.limit ?? 50);
    return pageOf(kept.slice(start, end), end < kept.length ? String(end) : null);
  };
}
