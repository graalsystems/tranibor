// What the fake CLI wrote down (mode `fake`): the state directory of `examples/tranibor_fake_cli.rs`.
import { existsSync, readFileSync } from "node:fs";
import { join } from "node:path";

export const stateDir = (): string => process.env.TRANIBOR_FAKE_STATE ?? "";

export const calls = (): string[] => {
  const file = join(stateDir(), "calls.log");
  return existsSync(file) ? readFileSync(file, "utf8").split("\n").filter(Boolean) : [];
};

export const claudeConnected = (): boolean => existsSync(join(stateDir(), "claude.connected"));
