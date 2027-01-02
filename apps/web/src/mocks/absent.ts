// SPDX-License-Identifier: Apache-2.0
/**
 * What a live build gets in place of the demo fixtures (`next.config.mjs`, `resolveAlias`).
 *
 * The fixtures are only ever loaded behind `IS_MOCK`, but the bundler emits the chunk of every
 * `import()` it sees, live build or not: 84 kB of fake data were shipped — and counted by the
 * bundle budget — with every live console. A live build resolves `@/mocks/data` and `@/mocks/live` (the
 * demo's scripted stream) to this file.
 */
export function mockApi<T>(): Promise<T> {
  return Promise.reject(new Error("the demo fixtures are not part of a live build"));
}

export const runEvents: never[] = [];

export function liveScript(): never {
  throw new Error("the demo fixtures are not part of a live build");
}

export const flowScript = liveScript;

export const demoFlowGraph = undefined;

export function mockAppApi<T>(): Promise<T> {
  return mockApi<T>();
}

export function mockAppFile(): Promise<Blob> {
  return mockApi<Blob>();
}

export function mockOrgAppApi<T>(): Promise<T> {
  return mockApi<T>();
}
