# 0397 — An action carries a file by its digest

- **Status**: accepted, 2026-12-29, by the product owner (story S100-22)
- **Concerns**: `apps/api/src/tranibor_api/services/action_files.py`, `services/action_outputs.py`, `effects.py`, the
  action's page (`apps/web/src/components/actions/sent-file.tsx`); amends
  [ADR 0380](0380-an-action-sends-what-a-step-wrote.md) point 5

## Context

An action sends what a step wrote (ADR 0380), texts and values only: a file that is not a text was refused. A
workflow that prepares a carousel, an image or a video could therefore publish its text alone, and somebody added the
file by hand on the network, after the approval and outside it. Two questions had to be answered together: how the
file reaches the connector, and what the approver sees of it.

## Decision

1. **A parameter holds a reference, never the bytes**: `artifact:<name>@<version>#sha256:<digest>`, written by the
   platform when `params` reads an output that is a file. A PDF, an image, a video, a sound or a font is a file
   whatever its bytes, and so is anything that is not UTF-8. A later version of the output changes nothing that was
   approved.
2. **The approver sees the file itself** on the action's page, read from the work item's own route and held against
   the digest of the reference. Another content is a warning, never a picture.
3. **The platform puts the content in when the call leaves**, as a `data:` URI (RFC 2397) in the argument, after
   checking the digest again. What decides the call (policy, conditions, `action_key`) reads the reference.
4. **Only where the operation asks for a file**: an argument whose schema has a `pattern` starting with `^data:`,
   such as `^data:(image/(png|jpeg)|application/pdf);base64,`, which also says the types it takes. Anywhere else the
   content would be published as a text, so the call is refused, and the proposal before it.
5. **Refused, with the reason**: a file of another work item, whoever wrote the reference; a work item that read
   restricted knowledge (ADR 0114), read again when the call leaves; a file inside a longer text, a title or a
   justification; more than 32 MiB for one call; a connector behind an outpost.

## Alternatives rejected

- **A short-lived address the connector's server downloads from.** It gives every such server a way into the
  platform's API, through network rules that forbid it today, and a capability that travels in a third party's
  arguments. It becomes worth it for files of hundreds of megabytes; nothing here needs them.
- **A public address.** Some networks (Instagram) fetch the file themselves and need one. That is a decision about
  publishing before the approval, and it is another story.
- **Sending any file anywhere and letting the server refuse.** A server whose argument is a plain text would not.
- **A `format` in the schema.** The profiles' closed subset has none for a file, and a `pattern` is checked by every
  validator, the server's included.

## Consequences

- An SVG or an HTML file: SVG is an image, hence a file; HTML stays a text.
- The API and the server hold the file in memory during the call, a third heavier in base64. A gateway in front of a
  server must accept bodies of that size, and so must the server: the MCP Python SDK refuses more than 4 MiB unless
  told otherwise.
- A message about a waiting action (an e-mail, the MCP door) shows the reference, not the file: the action's page does.
