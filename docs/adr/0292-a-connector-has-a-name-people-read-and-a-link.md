# 0292 — A connector has a name people read and a link to its application

- **Status**: accepted, 2026-12-13 (the owner's request of the same day: rename the tools in the application, or
  give them an alias, and open the tool from the list of sources); story S63-136
- **Concerns**: `org_connectors.title`, `org_connectors.website_url`, `services/connector_view.py`
  (`title_of`, `website_of`), `PATCH /orgs/{org}/connectors/{name}`, `OrgConnector`, `AskConnector`,
  `ConversationSource` (additive, `contract-change`); builds on
  [ADR 0277](0277-ask-uses-the-mcp-servers-an-administrator-opens-to-it-each-member-as-themselves.md)

## Context

The list of sources Ask can use showed the title a connector's server announced, else its technical name. Two
applications were renamed while their connectors kept the former name: `name` is the key of tool names
(`<connector>__<operation>`), addresses, connected accounts, grants and audits, so it cannot follow a brand.
Nothing led from a source to the application behind it, although an MCP server may announce one (`websiteUrl`).

## Decision

1. **An alias, never a rename of the key.** `title` (80 characters) and `website_url` are the organisation's own
   words on its connector. An empty text clears one. `name` is unchanged and is shown beside a different title.
2. **Order**: the organisation's, else what the server announced at its last discovery (`serverInfo.title`,
   `serverInfo.websiteUrl`), else `name` and no link. `title_source` and `website_url_source` say which.
3. **A link is followed only on `http` or `https`**, with a host and no credential; a server's only on `https`:
   it is third-party text that becomes a link. It opens in a new tab with `noopener noreferrer`.
4. **The model reads the organisation's alias only**: `[Keystone, ophelie]` before a tool's description, so a
   question that says "Keystone" finds the tools. A server's announced title is shown to people but not sent to
   the model: no digest guards it, as one does a tool's definition (ADR 0254).
5. **Who**: whoever may write the connector's description (ADR 0279). Audited as `org.connector.rename`.

## Rejected alternatives

- **Renaming `name`**: breaks tool names in running discussions, connected accounts, grants and bindings.
- **Only relying on the servers**: a third party's server cannot be changed, and two connectors to one server
  would read the same.

## Consequences

- A server that changes its title is seen at its next discovery. A connector that answers people only is skipped
  by the schedule (ADR 0254 §4): an administrator presses *Discover*, or writes the alias.
- Writing an alias changes the tools' descriptions, hence the cached prompt prefix once (ADR 0283).
