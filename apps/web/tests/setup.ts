import "@testing-library/jest-dom/vitest";
import { afterEach } from "vitest";
import { loadCatalogue } from "@/lib/i18n/core";

// French is a chunk of its own in the browser (fetched on demand); the tests read it at once.
await loadCatalogue("fr");

// Each test is a fresh tab: a workflow draft kept by one test (S23-06) must not show up in the
// next. Tests in the node environment have no window.
afterEach(() => {
  if (typeof window === "undefined") return;
  window.sessionStorage.clear();
  // Nor the address: a page that keeps its selection in it (the inbox's `?item=`) starts afresh.
  window.history.replaceState(null, "", "/");
  // The chosen theme and the collapsed sidebar (ADR 0043) do not carry over from one test to the next either.
  window.localStorage.removeItem("tranibor.theme");
  window.localStorage.removeItem("tranibor.sidebar");
  delete document.documentElement.dataset.theme;
  delete document.documentElement.dataset.sidebar;
});
