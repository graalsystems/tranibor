// SPDX-License-Identifier: Apache-2.0
// The types of `catalogue-loader.mjs` (a webpack loader the bundler runs, see its header) for the test that imports it.
export function indexCatalogue(source: string, englishSource: string, path?: string): string;
export function groupCatalogue(source: string, path?: string): string;
export default function catalogueLoader(
  this: { resourcePath: string; addDependency(path: string): void },
  source: string,
): string;
