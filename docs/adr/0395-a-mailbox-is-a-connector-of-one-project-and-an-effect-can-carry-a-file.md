# 0395 — A mailbox is a connector of one project, and an effect can carry a file

- **Status**: accepted, 2026-12-30 (stream S112)
- **Concerns**: the plugin `mailbox` of the catalogue, `plugin-server.schema.json` (`egress`, `arguments`), a mail pass
  beside `reconcile_tracker`, `services/triggers.py`; builds on
  [ADR 0096](0096-a-plugin-s-code-runs-as-an-mcp-server-the-platform-runs.md)

## Context

A small business has a mailbox at its operator or a consumer provider. The catalogue has Microsoft 365, by person or for
a shared mailbox. Nothing speaks IMAP and SMTP. Three facts of the code shape the answer:

- a project whose tracker is external refuses triggers and schedules (409). If the mailbox were the project's tracker,
  as `microsoft-365-desk` is, the phone's messages could not enter the same project;
- a plugin server's network rule opens port 443, or the port of an `https` address: `imaps://…:993` opens nothing;
- an action sends texts and values, never a file: a quote cannot be attached.

## Decision

1. **A plugin `mailbox`**, in the catalogue, speaks IMAP and SMTP over TLS with an application password or OAuth where the
   provider gives one. One instance is one mailbox, reserved to one project (ADR 0393).
2. **It is not the tracker.** The project keeps the internal one. A pass beside the tracker's reads new messages every
   minute through a read operation, and opens or completes a work item by the same path as a trigger.
3. **A message on an open work item is kept on it.** Today a second call for the same key answers `already_open` and its
   content is lost. A trigger may say `when_open: append`: the message is recorded on the work item, the next step that starts
   reads it as data, and the card shows it. The running workflow is not signalled: it keeps every signal it does not know,
   and one could satisfy a wait. The phone uses the same rule.
4. **The network rule names its ports.** `egress` accepts `imaps`, `smtps` and `smtp` addresses, on ports 993, 465 and 587
   only, checked by the same guard against private addresses. The server resolves once and connects to what it checked,
   with TLS verified; it speaks nothing in clear. A plain Kubernetes policy cannot name a host: there, the ports open to
   every public address, and only Cilium's form holds the server to its mailbox.
5. **An argument can be a file.** For an action of a workflow, not for a tool an agent calls by itself. An operation declares an argument of format `artifact`: the value is an output of the
   action's own work item. The approver sees its name, size and digest; the approval pins the digest; the content is
   read after the approval, checked, and sent with the call. It is never written in the action's record.
6. **Sending is not idempotent and says so.** The message's identifier is made from the action's key. Before a retry the
   server looks for it in the Sent folder. When it cannot tell, it answers doubt, not failure: `isError` with
   `structuredContent.in_doubt`, which the platform believes from a server it runs itself and from no other.

## Consequences

- The text of a mail goes into fields, as a phone message does. Its attachments are inputs of the work item, by the
  checks of handed files; one that is refused is named on the work item, and the mail is not lost.
- A pod per mailbox: about 64 MiB each. Good for a hundred, to be read again beyond.
- Gmail's own API needs a security assessment for reading; IMAP with an application password does not, and asks for
  two-step verification on the account. The procedure of the plugin says it, provider by provider.
