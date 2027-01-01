// SPDX-License-Identifier: Apache-2.0
/** `{name}` placeholders in a message are replaced from `values`: the console's catalogue and the apps'. */
export function fillMessage(
  message: string,
  values?: Record<string, string | number>,
): string {
  if (!values) return message;
  return message.replace(/\{(\w+)\}/g, (whole, name: string) =>
    name in values ? String(values[name]) : whole,
  );
}
