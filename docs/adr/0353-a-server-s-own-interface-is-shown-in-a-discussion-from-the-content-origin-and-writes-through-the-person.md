# 0353 — A server's own interface is shown in a discussion, from the content origin, and writes through the person

- **Status**: proposed, 2026-12-22 (product owner's request of the same day: the official Atlassian server working in
  Ask, "and notably its graphical part", as another client draws a Jira issue)
- **Concerns**: the MCP client (`tranibor_adapters.mcp`), an MCP connector's configuration (`interfaces`,
  `interface_domains`), the operations a discovery keeps, the turn of the house assistant
  (`services/agent_sessions.py`), the content host (`content/`), the console's thread; builds on
  [ADR 0301](0301-a-page-runs-in-a-frame-that-reaches-nothing-from-an-origin-of-its-own.md) (the content origin),
  [ADR 0277](0277-ask-uses-the-mcp-servers-an-administrator-opens-to-it-each-member-as-themselves.md) and
  [ADR 0282](0282-ask-offers-every-operation-of-an-opened-connector-the-service-decides.md) (Ask as the person),
  [ADR 0284](0284-a-two-step-write-is-previewed-at-the-source-and-confirmed-once.md) (a write is confirmed) and
  [ADR 0253](0253-an-operation-s-access-and-effects-are-the-organisation-s-to-classify-a-server-only-suggests.md)

## Context

MCP Apps (SEP-1865, stable since 2026-01-26, extension `io.modelcontextprotocol/ui`) lets a server attach an
interface to a tool: the tool's `_meta.ui.resourceUri` names a `ui://` resource, an HTML page the client frames and
feeds with the call's arguments and result over `postMessage`. The page may call its server's tools, ask to open a
link and suggest a message. Ask reads such servers as text only: it declares no such capability, and drops `_meta`.

The page is code a third party wrote, shown inside a console where the person is signed in. It differs from a page a
model wrote (ADR 0301) in two ways: it needs its call's data and its server to be of any use, and it often loads its
script from the vendor's own domains. Three things must hold whatever the page does: it reaches neither the console
nor its session, it sends what it shows nowhere an administrator did not approve, and it writes nothing the person
did not confirm.

## Decision

1. **Off until an administrator turns it on, per connector.** `interfaces: true` on a direct `mcp` connector shows
   them, in the discussions of the house assistant only, and only while the connector is open to Ask. Without it
   nothing is kept and nothing changes. The client always declares the capability; a server that has no interface
   ignores it.
2. **What a discovery keeps.** `connector_operations.interface` keeps the resource's address and the tool's
   visibility. It is read again at each discovery and is never a drift: it changes nothing a tool does. A tool the
   server reserves to its interface (`visibility: ["app"]`) is offered to no model.
3. **What a call keeps.** After a successful call of a tool that has an interface, `conversation_interfaces` keeps
   its arguments and its whole result, secrets masked, at most 256 KiB (a larger one shows no card), for the owner
   of the discussion alone (row-level security on the organisation and on the person). It goes with the discussion.
   The answer lists its cards (`messages[].interfaces`); the model is told, in the tool's result, that the person
   sees one.
4. **Opened by its owner, from a browser session.** The console asks for an address, which opens one frame for five
   minutes. The page is read then at its server, as the person. The address names the page's digest, and everything
   is asked again when it is served: the session, the discussion, the connector and what it is allowed.
5. **Framed from the content origin.** The outer frame is a shell of the platform, on the content origin, with one
   script of ours that relays messages and reads none. The inner one is the server's page, in an opaque origin
   (`sandbox="allow-scripts allow-forms"`, never `allow-same-origin`), with no form action, no worker, no powerful
   feature. A deployment with no content origin shows no card.
6. **Domains are approved, never taken from the server.** The page's policy names a domain only when the server
   declares it for that use **and** the connector's `interface_domains` lists it. The rest is refused, and the card
   names what it asked for and did not get. What a card shows can be sent to an approved domain: the setting says so.
7. **Its calls go through the API.** Its own server's tools only, those visible to the app, as the person, under the
   filters a turn applies. **A write reaches nothing**: it is filed as a proposal, decided in the console's own card
   outside the frame, and the page gets the outcome. Asking twice makes two proposals: a click is not a retry.
8. **What the console does for a page.** It gives it the console's colours, language and time zone; it lets it set
   its height within bounds; it opens a link once the person agrees, seeing the address. **While the person is in the
   card**, and never by itself, the page may take the full window and put a suggested message in their empty box,
   which they send or not. Reading resources, changing what the model knows and sampling are not offered, and not
   declared.

## Consequences

- An administrator who turns interfaces on trusts the server with what the person does in its card, and with nothing
  else they type: the keyboard is the card's only once the person went in it, by a press or the Tab key, as for a
  page a model wrote (ADR 0301 point 9). The first press on a card lets the person in and does nothing else. A card
  that takes the keyboard by itself gives it back, and is stopped the third time.
- What a frame can do to its tab, a card can too (ADR 0301): in Firefox and WebKit it sends the person back to the
  console's previous page, without a gesture. Measured in the three engines; Chromium does not let it.
- The page is the server's current one at each opening, with the data of the call: an old answer shows what the call
  returned, until the page itself reads again.
- A page that needs a domain nobody approved is drawn in part, or not at all. The card says which.
- A page that needs storage of its own finds none: its origin is opaque.
- A card's calls are booked as tool calls and bounded to 60 a minute for a browser session. They run no model.
- Runs, plugins' assistants and shared discussions show no card.

## Alternatives considered

- **Draw our own card for Jira.** One vendor, one card to maintain, and nothing for the next server.
- **Take the domains the server declares**, as the specification allows. A server compromised, or bought, would then
  choose where a person's data goes.
- **Let the page write directly**, its click being the person's. A page can click for them: nothing in a frame proves
  a gesture to the platform.
- **Frame the vendor's page from the vendor's site.** It would carry the person's cookies there, and most forbid it.
