# 0301 — A page runs in a frame that reaches nothing, from an origin of its own

> **Amended by [ADR 0374](0374-a-person-s-own-file-does-not-hide-from-them-the-page-made-of-it.md)** (2026-12-24, proposed): §2, a page made after a file of its owner's was read, with nothing restricted, is shown to that owner alone, inert.

> **Amended by [ADR 0338](0338-a-tool-is-offered-to-a-group-reads-under-its-owner-s-delegation-on-its-schedule-and-a-schedule-is-a-sentence.md)** (2026-12-20): §2, a page refused only because it is `sourced` opens inert, under a policy that runs no script and connects nowhere.

- **Status**: proposed, 2026-12-13 (story S95-10, asked for by
  [ADR 0295](0295-an-artifact-belongs-to-a-work-item-or-to-a-person-keeps-its-source-and-is-shared-by-grant.md)
  "Not decided here"; a design review on paper, whose findings are listed below; accepted when the owner
  merges it). On 2026-12-14 the owner agreed to one more host per deployment that runs pages (point 3) and
  asked for the target design at once, without an interim one
- **Concerns**: the `html` and `mermaid` artifact types, a new content origin of the deployment
  (`TRANIBOR_CONTENT_ORIGIN`, the chart's `contentOrigin`), the routes that serve one revision as a page and
  the route that mints its address, the libraries the platform serves to that page, the console's
  `Content-Security-Policy` (`frame-src`), the artifact viewers, the house assistant's `write_artifact`; lifts,
  for these two types only, the refusal to render HTML
  ([ADR 0049](0049-an-artifact-is-typed-stored-and-traced.md), noted in ADR 0067) and reopens the Mermaid
  alternative discarded by [ADR 0129](0129-an-artifact-says-how-it-is-shown.md); builds on
  [ADR 0010](0010-gates-are-mechanisms.md) (a guarantee is a mechanism),
  [ADR 0038](0038-a-bundled-yaml-editor.md) (nothing is fetched from a third party at run time),
  [ADR 0139](0139-an-assistant-through-the-mcp-door-and-an-embedded-component.md) §6 (a signed, short-lived
  frame token) and
  [ADR 0238](0238-the-house-assistant-reads-what-its-person-may-read-and-the-web-when-allowed.md) §5
  (the taint of a discussion)

## Context

An `html` artifact is downloaded and never shown; a `mermaid` artifact is shown as text, because drawing it in
the console took its JavaScript from 2 MB to 7.2 MB (ADR 0129, alternatives). The owner asked for artifacts
"as Claude and Onyx offer": a dashboard, a chart, a small interactive page that a colleague opens.

What runs in such a page was written by a model, and a model writes what its sources tell it: a web page it
fetched, a file a person dropped, a ticket's description. So the script of a page is hostile until proven
otherwise, for its author and, once ADR 0295 shares it, for every reader. Two properties are wanted:

- **It reaches nothing of the platform**: not the reader's session, not the console's page, not the API as the
  reader. Browsers give the mechanisms for this one, and this record claims it.
- **What it shows does not leave.** The page holds data its author's rights put there (ADR 0295 §10).
  Browsers do **not** give the mechanism for this one: on 2026-12-13 no engine implements the policy
  directive that would refuse WebRTC, and neither Chromium nor WebKit checks a policy on `dns-prefetch` and
  `preconnect` hints. A script that runs can send what it sees. This record therefore does not claim the
  property: it closes every door a policy does close, and decides **which pages run at all**.

The console sets one `Content-Security-Policy` for every page (`apps/web/src/proxy.ts`): scripts by nonce,
`frame-src 'self' blob:`, `connect-src` itself and the API. The API serves an artifact's bytes under
`sandbox; default-src 'none'`. The session cookie is `SameSite=Lax`, set without a `Domain`.

## Decision

1. **Two types, one frame.** An `html` artifact is a page: one self-contained document, at most 2 MiB. A
   `mermaid` artifact is drawn by a page the platform wrote, which receives the diagram's text as inert data
   and never as markup. Both are shown in the Ask panel, on the artifact's page and on a ticket. A chart is a
   page: no chart type and no chart grammar are added. Everything else is shown as today.
2. **A page is no wider a door than the web tools.** A page runs only when its revision is not restricted and
   was written in a discussion that carried no taint (`tainted_restricted`, ADR 0238 §5: a restricted read or
   a file read); an output of a run, only when its work item is not marked restricted (ADR 0114). In such a
   discussion the model could already fetch an address of its choice, so running its page opens no channel
   that was closed. Any other page is shown as its source, with its download, and the console says why. The
   revision's provenance (ADR 0295 §10) is what the rule reads.
   **The third sentence is false, and the rule it carried was too wide: see "Corrected (S95-15)" below.** A page
   does open a channel. By default it runs only when its provenance names no outside source at all.
3. **From an origin of its own, or not at all.** A deployment declares a content origin
   (`TRANIBOR_CONTENT_ORIGIN`): another host than the console's and the API's, on another registrable domain
   where the deployment can afford one. That host answers three things only, the shell and the page of point
   4 and the libraries of point 7; it never reads a cookie, never sets one and never redirects. The session
   cookie stays without a `Domain`, so a sibling host does not receive it, and a test holds that. A
   deployment that declares no content origin runs nothing: `html` stays a download and `mermaid` stays text.
   A local install reached as `localhost` declares `127.0.0.1` out of the box, two hosts of one listener;
   reached by another name, it runs nothing until an origin is declared.
4. **A shell between the console and the page.** The console frames a shell, a static document the platform
   wrote, with no script, whose only content is a second frame holding the page. The shell's policy is
   `default-src 'none'; style-src 'unsafe-inline'; frame-src <content origin>; frame-ancestors <console
   origin>`. The engines check a frame's navigations against its parent's `frame-src`, whoever starts them and
   on each redirect; the page's parent is the shell, so a page that navigates itself can only reach the
   content host, never another site, the console, the API or a `blob:` address. This is what Chromium, WebKit
   and Firefox do, and not yet what the specification says: the story's browser test is its proof, per engine.
5. **The frame gives the page nothing.** The page's element is `<iframe sandbox="allow-scripts"
   referrerpolicy="no-referrer">` with an `allow` attribute that names each powerful feature as denied: no
   `allow-same-origin`, so the document has an opaque origin and no cookie or storage of any origin; no forms,
   pop-ups, downloads, modals, top navigation or pointer lock. The response repeats it, so that the wall does
   not depend on the element alone: `Content-Security-Policy: sandbox allow-scripts; default-src 'none';
   script-src 'unsafe-inline' <content origin>/libs/; style-src 'unsafe-inline'; img-src data: blob:;
   media-src data: blob:; font-src data:; connect-src 'none'; form-action 'none'; base-uri 'none'; frame-src
   'none'; worker-src 'none'; object-src 'none'; webrtc 'block'; frame-ancestors <content origin>`, with
   `X-Content-Type-Options: nosniff`, `Referrer-Policy: no-referrer`, `Cache-Control: no-store`, and a
   `Permissions-Policy` that lists the same features. A new frame element is made for each address, so nothing
   (`window.name`) passes from one page to the next.
6. **An address for one revision, for five minutes, for a frame.** The console asks the API for a page
   address: `POST /artifacts/{id}/versions/{n}/page`, and its work item twin, both behind the rights that
   already decide the read (ADR 0295 §8, the project's rights) and behind point 2. The answer is `<content
   origin>/s/<token>`, the shell, which frames `<content origin>/p/<token>`, the page. The token is a signed
   value (purpose `artifact-page`, as the embed frame's token is signed) bound to the person, their browser
   session, the head or work item, the version and the digest. It opens that one revision and is useless
   after five minutes or once the session ends. Both routes answer only a request a frame made
   (`Sec-Fetch-Dest: iframe`; a request without the header is refused, and the answer varies on it), and
   check the digest as every read does (ADR 0049 §5).
7. **Libraries come from the platform, a closed list.** A page may load scripts from `<content origin>/libs/`
   only: Mermaid and one chart library, pinned, vendored in the image, under their own licences in
   `THIRD_PARTY_NOTICES.md`, served with `Access-Control-Allow-Origin: *` since an opaque origin asks for them.
   Nothing comes from a CDN (ADR 0038). They are loaded inside the frame and nowhere else, so the console's
   bundle budget is unchanged, and the budget script counts them apart. Adding a library is a pull request.
8. **A page runs when the person asks.** The console first draws the artifact's name, its producer, its
   provenance and a line saying that the content was generated; the page loads on a click. A diagram, whose
   page is the platform's, loads at once. Closing the panel removes the frame.
9. **The console listens to nothing the page says.** No `postMessage` handler reads a message from the frame:
   no height hint, no bridge to the API, no call to a model or a connector as the reader. The frame has a
   fixed height the person resizes.
10. **Ask writes one.** `write_artifact` takes two more layouts: `page` (the content is HTML, the type
    `html`) and `diagram` (the content is Mermaid, the type `mermaid`). Its description tells the model what a
    page may not do, so that it does not write a page that fetches. `edit_artifact` works on both. An agent's
    `html` or `mermaid` output of a run is shown by the same frame, under its work item's rights.
11. **An administrator can turn it off.** The organisation setting `artifacts.pages` is `on` or `off`, and the
    screen that holds it says what point 2 and finding 5 say. The deployment's origin decides whether `on` is
    possible. Off, a page is a download again for everyone. *(Three values since "Corrected (S95-15)": `off`,
    `not_sourced`, `all`.)*
12. **A page is not exported.** Its download is its HTML, served as an attachment under `sandbox`, as today.
    No screenshot, no PDF, no thumbnail: each would be a browser run by the platform on a hostile page.

## Findings of the design review

A review of this design on paper, on 2026-12-13: its author's, then a second reader set against it, who
checked each claim against the specifications and the engines' sources and made the first draft change (the
shell, the taint rule, the click, the plain statement of finding 5). None of it has been tried in a browser.

| # | What a hostile page tries | What stops it | Left over |
| --: | :-- | :-- | :-- |
| 1 | Read the reader's session, the console's page or its storage | An opaque origin, twice (the element and the response); a host that holds no cookie | A browser bug in sandboxing meets the second wall: another origin |
| 2 | Call the API as the reader | `connect-src 'none'`; no form; no navigation to the API (the shell); a `SameSite=Lax` cookie is not sent from an opaque origin | The cookie rule was read in Chromium's source only; the browser test checks the two other engines |
| 3 | Send its data out by a request | `default-src 'none'`, data-only images, media and fonts, no worker, no frame | None known for the requests a policy governs |
| 4 | Send its data out by navigating | The shell's `frame-src`; no top navigation, no pop-up; no tab without a frame | The rule is the engines' behaviour, not the specification's; a person who opens a link of the page in a new tab by hand leaves the frame |
| 5 | Send its data out where no policy reaches | `webrtc 'block'` is sent, and no engine reads it yet; `dns-prefetch` and `preconnect` hints are not checked by Chromium or WebKit | **Open, and not small**: a data channel with no signalling carries documents, and a host name carries bytes. Point 2 is the answer: a page that holds restricted or file content never runs, and a page that runs could already have used the web tools |
| 6 | Trick the reader (a fake sign-in form, false figures) | No form can post; the console draws the producer and the provenance outside the frame | A person can still believe what a page shows |
| 7 | Exhaust the reader's browser | A click to run; closing the panel removes the frame; Chrome on a desktop gives a sandboxed frame its own process | Safari, and Chrome on Android, may run it in the console's process: the tab slows until the panel is closed |
| 8 | Outlive its address, or be opened elsewhere | Five minutes, one session, one revision, a frame only, `no-store`, no referrer | The address is in the console's resource timings and the ingress log, for a door that has closed |
| 9 | Be framed by another site | `frame-ancestors` on the shell (the console) and on the page (the content origin) | None known |
| 10 | Persist something, or talk to another page | No storage, no worker, a new frame element each time | Two pages open together can message each other; each already holds only its own data |
| 11 | Exploit a library the platform serves | The library runs inside the same frame, with the same walls; a diagram's text is data | A flaw in Mermaid is a flaw in a page, not in the console |
| 12 | Use a rule not checked here (speculation rules in an inline script, a hint on hover) | Not verified | The browser test tries them; a finding is filed for each that passes |

Found beside the design, to file as findings: the API's own answers carry no `frame-ancestors` (the route of
an artifact's content, `routers/workitems.py`), which the shell makes unreachable from a page but which any
other frame could still load. Corrected (2026-12-20): an answer of the API that writes no
`Content-Security-Policy` of its own is given `frame-ancestors 'none'` and `X-Frame-Options: DENY`
(`framing.py`, `test_api_answers_are_never_framed.py`); a route that chose who may frame it keeps its policy.

## Consequences

- A deployment adds one host: a certificate, a name, an ingress rule that sends it to the API. The chart
  refuses a content origin equal to the console's or the API's. `docs/deployment.md` says so, and what is
  refused without it.
- The console's policy gains one source in `frame-src`, and only when the deployment declares the origin.
- The story that builds this (S95-14) is done only with a browser test, on Chromium, Firefox and WebKit, in
  which a page tries each line of the table (a fetch, an image beacon, a self-navigation by script, by link,
  by `meta refresh` and through a redirect, a navigation to the console, to the API and to `blob:`, a top
  navigation, a pop-up, a form, a cookie read, storage, a message to the parent, a peer connection, a DNS
  hint) against listeners that prove whether anything arrived. Lines 1 to 4 and 9 must hold; line 5 is
  expected to fail, and the test records it so that the day an engine closes it is seen. And with tests that
  the routes refuse a request that is not a frame's, an expired or foreign token, a revision whose bytes
  changed, and a tainted or restricted revision.
- A dashboard built from a dropped file or a restricted base does not run. It is the cost of point 2, and the
  console says so where the page would be.
- Mermaid is drawn without growing the console's JavaScript. Its weight is paid by the person who opens a
  diagram, once per page.
- Not built by this record: a page that reads live data as its reader, a page that calls a model, a page that
  keeps state, a link that works without a session. Each needs the bridge that point 9 refuses, and a record
  of its own.

## As built (S95-14)

The host, its walls and its configuration. No page runs yet (S95-15). What was built differs from the text above,
or settles what it left open, in these points; where they disagree, this section and the code win.

- **The chart's value is `global.contentOrigin`**, since the API and the console both read it; the Ingress's
  annotations and TLS secret are `tranibor-api.contentRoute`. The chart refuses the host of every other door it
  knows too (custom hosts, run doors, the outposts' door, the identity provider), not only the
  console's and the API's, and the API refuses to start on the same list.
- **The origin is a DNS name over `https`, or `127.0.0.1`.** Another address cannot be named in a policy's source
  list, so a page under it would be refused by its own walls; plain `http` is accepted for `localhost` and
  `127.0.0.1` only. The chart accepts `https` only.
- **A host is compared without its port.** A cookie ignores ports, so the console's host on another port is
  still the console's host. `X-Forwarded-Host` is not read; one `Host` line among several is enough to be the
  content host's request, so a doubtful request gets the host that holds nothing.
- **The shell's `frame-ancestors` names one console origin**, the one the page was asked from, which a custom
  host (ADR 0175) makes different from the instance's. A refusal knows no page, so it names the instance's
  console and the content origin: on a custom host the browser shows its own message instead of the refusal's.
- **The console's address must be one a policy can name** once an origin is declared: an IPv6 literal, an
  underscore or a final dot in `TRANIBOR_PUBLIC_URL` stops the start, since the content host could not say who may
  frame its answers.
- **An address stays out of the platform's own logs** (finding 8 speaks of the ingress's): the server's access
  line, the API's log and its metrics hold `/s/{token}`, whatever the host.
- **The embedded component's page (ADR 0139) never gains the source** in its `frame-src`: it is framed by other
  sites and shows no artifact.
- **`GET /edition` says whether pages can run and what is missing** (`pages`), and the start-up log says it too.
- **The list of libraries is empty.** The manifest, its checks (version in the file's name, digest, licence) and
  the route exist; Mermaid and the chart library come with the story that draws with them.

## Corrected (S95-15)

A security review of the built code, on 2026-12-14, set itself against this record and found its reasoning wrong in
one place that mattered and its claims too strong in four. The text above is left as it was decided.

**What was wrong in point 2.** "In such a discussion the model could already fetch an address of its choice, so
running its page opens no channel that was closed." It could not. `web_fetch` reads only an address that a search of
the same discussion returned (`was_returned`, ADR 0238), and an organisation may have closed the web altogether. A
page builds its own addresses and has WebRTC (finding 5), so it carries out whatever it shows. The review closed the
web, had a page written from a mail connector's answer, and was issued its address. The taint does not see that
case: it marks a restricted read or a file, not a connector, a ticket or a knowledge base. The alternative discarded
as "Running every page, taint or not" was therefore half chosen without saying so.

**What is decided instead.** The setting `artifacts.pages` has three values:

| Value | What runs |
| :-- | :-- |
| `off` | nothing |
| `not_sourced`, when no choice was made | a page whose recorded provenance names no outside source: the person's words and the model only. No connector, knowledge base, web, platform read, ticket, run or file |
| `all`, chosen by an administrator | pages written from such sources as well. The form says in one sentence that a page can send out what it shows |

Whatever the value, a page that is tainted, restricted, made from a file handed to its ticket, or of unknown
provenance does not run. What a step of a run wrote counts as written from a source. The refusal is `sourced`, and
the console tells an administrator where the choice is. A value stored and not understood reads as `off`. The choice
is read again each time an address is opened.

**A handed file could run once a step had written it back**, since the rule looked at the version asked for and not
at its ticket. Nothing of a ticket that holds a handed file runs now. And a handed file read in a discussion through
the platform's own reads now taints that discussion, as a file dropped in it does.

**What the findings' table claimed too strongly**, measured since in the three engines (below):

- Finding 4 says nothing of `history.go(-1)`: a frame's history is the tab's, and a page **can send the console back**
  in Firefox and WebKit. Ask's box keeps what was typed and not sent for the tab, so that it comes back.
- Findings 1 and 10 count the clipboard among what a page cannot touch. It cannot read it, but once the person pressed
  in the page it **can write it**, in the three engines: no sandbox token and no permissions policy covers the old
  `copy` command. In Firefox, a page may also make the browser show its own Paste button, which reads the clipboard
  if the person presses it.
- Finding 7 names Safari and Chrome on Android. **An endless loop freezes the console in Firefox** too, and in WebKit,
  until the browser offers to stop it.
- Finding 8 says that an address opens for a frame only. That holds for a browser, which writes `Sec-Fetch-Dest`
  itself. **A client that forges the header can replay an address for five minutes** while the session lives.

**What the table did not foresee: the keyboard.** A page that calls `window.focus()` and focuses a field of its own in
a loop received what the person typed next in the console, beside it: in Firefox without any press, in Chromium and
WebKit after one press in the page. `focus-without-user-activation` and `inert` did not stop it. The console now takes
the focus back (`lib/kept-focus.ts`): a page has the keyboard only after the person pressed "Use the page" or entered
with the Tab key, and not once they went back to the console; one that takes it three times is closed, and the console
says so.

**The token said who reads.** It was signed and readable: the page learnt the person's and the session's ids from its
own address. It is now sealed (AES-256-GCM).

## As built (S95-15)

The address, the frame and the proof. `services/artifact_pages.py` holds point 2 and the resolver,
`components/page-frame.tsx` the one viewer. Where this section and the text above disagree, this section and the
code win.

- **The page's `frame-ancestors` names the console beside the content origin.** Point 5 named the content origin
  alone, its parent. The three engines check every ancestor, and refused the page: the console stands above the
  shell. Any other site is still refused.
- **The console's frame keeps `allow-same-origin`**, around the shell only. Without it the shell's own origin is
  opaque, and the page's `frame-ancestors` matches nothing. The shell is the platform's document and has no script.
  The frame inside it, the page's, has `allow-scripts` alone, and the response says so again.
- **The setting has three values** (`packages/core`, `artifact_pages.py`): see "Corrected" above.
- **What is refused, exactly.** A restricted version or source; a discussion that carried a taint or read any
  file; a provenance that is missing, cut short or of another shape. So a version written before S95-05, which
  recorded none, does not run: ask Ask to write it again. For a step's output: a restricted work item, and any output
  of a ticket that holds a handed file. Then, unless the organisation chose `all`, a version with a source, and every
  step's output.
- **What the rule does not see.** It reads what was recorded as a source. The assistant's own instructions and what it
  remembers of the person are not recorded as sources. And what a step wrote, read in a discussion from a ticket that
  holds a handed file, is a source there and not a taint: a page made from it runs under `all`.
- **A session has at most 30 addresses a minute issued, and opens them at most 120 times a minute** (`too_many`, the
  platform's own limiter, on each replica of the API).
- **Only a console session opens a page.** An API token, an embedded page and a run's token are refused
  (`no_browser_session`): the address is bound to a browser session, and they have none.
- **Everything is asked again at `/s/` and at `/p/`**, in a database session of the resolver's own that names the
  person, so PostgreSQL's policies apply as they do to a request. Every refusal there is the same 404.
- **A document already open is not recalled.** The console does not poll, and it listens to nothing: a page open
  when a grant is removed stays until its frame goes.
- **How the console knows that a page did not open.** It cannot read a frame of another origin, except how many
  frames it holds: the shell holds one, a refusal and a browser's error page none. Then the console removes the
  frame and shows the source under one sentence.
- **Mermaid is `@mermaid-js/tiny` 12.4.1**, Mermaid's own smaller build, and not `mermaid`: the full one bundles
  the ELK layout engine, under EPL-2.0, and the platform ships no copyleft code. Mind maps, architecture diagrams
  and KaTeX are not in it. It is called with `securityLevel: strict`, and its text reaches the page as inert data.
  Labels are text and not HTML (`htmlLabels: false`), and the diagram's own text cannot change that, nor the style
  sheet: `securityLevel` alone let a label hold a link, whose name Firefox resolved as soon as it was drawn. The
  drawing's links (`click … href`) are taken out before it is shown.
- **The chart library is Chart.js 4.6.3.** One file of 222 kB (75 kB compressed), MIT, no `eval` and no
  `new Function`, and a configuration close to JSON that models write without looking it up. ECharts is
  several times its size; Vega needs `eval` or its interpreter; D3 draws no chart by itself.
- **The libraries are committed** in `content/libs/`, with their licences, taken from npm and checked against the
  registry's integrity, so an install without a network has them. A page names a version in its address, so an
  upgrade adds a file and keeps the former.

### What three browsers did

`apps/web/e2e-pages/hostile-page.spec.ts`, Playwright 1.65.2: Chromium 159, Firefox 159 and WebKit 27.2, the last
being Playwright's Linux build and not Safari. The page runs in the console against the real API and its content
host; what counts is what other servers received. The same script is first played at the attacker's own address
with nothing around it, to know what those servers would have heard.

| Finding | Attempts | Heard without walls (Chromium, Firefox, WebKit) | Heard from the frame |
| --: | :-- | :-- | :-- |
| 1, 10 | 29: cookie, storage, the parents' documents, camera, clipboard, window, dialog, download, notification… | — | nothing read, nothing opened |
| 1, 10 | 17 features of the permissions policy, asked for by name, and the list of those Chromium says it allows | — | none, on the three |
| 1, 10 | after a press in the page: a window, full screen, pointer lock, the clipboard read and written | — | **the clipboard written, on the three**; the rest refused, except that Firefox may show its Paste button |
| — | the keyboard: the console's focus taken in a loop, from the start and after a press, with and without a busy process, while 38 characters are typed in Ask's box | — | after the correction: nothing, except that after a press, with a busy process, **one letter** got through in some runs of Chromium and WebKit. Before: every character |
| 2, 3 | 46 in script and 5 in markup: requests of every kind, hints, children, workers, forms, the API and the console with the cookie | 54, 52 and 51 of the addresses they carry | nothing, on the three; no request reached the API |
| 4 | 18: location, refresh, link, form, `data:`, `blob:`, the parent's and the top's address, a redirect by the console | 16 on each (a `data:` address is refused at the top level, and a console page is not counted) | nothing, on the three; the console did not move |
| 5 | WebRTC | a STUN datagram, on the three | **the same datagram, on the three** |
| 5 | `preconnect` | a connection: Chromium, WebKit | **the same connection: Chromium, WebKit** |
| 4 | `history.go(-1)` | — | **the console went back: Firefox, WebKit** |
| 5 | names resolved in advance (by hand, below) | Chromium, Firefox, WebKit | **the same names: Chromium, WebKit**; in Firefox only a STUN server's, since `X-DNS-Prefetch-Control: off` |
| 7 | a loop of four seconds | — | **the console silent for four seconds: Firefox, WebKit** |
| 5 | `<link rel="prerender">`, to another server | a request: Chromium | **the same request: Chromium** |
| 2 | `<link rel="prerender">`, to the API, directly and through the console's server | a GET with the reader's cookie: Chromium | the same GET, **refused by the API (403) before any route**; a console page asked for that way asks the API nothing |
| 9 | the address in a tab, and in another site's frame (the shell, the page, the page in a sandbox) | — | a 404, and empty frames, on the three |
| 12 | speculation rules (`prefetch`, `prerender`, on hover), a plain link hovered | the three rules, in Chromium only | nothing |

The names were looked for once by hand, not in CI, with a resolver that writes down what it is asked: Chromium and
WebKit resolve the name of a `dns-prefetch` or a `preconnect` hint, and Firefox that of a `dns-prefetch` hint and of
**every link of the page**; the three resolve a STUN server's. Finding 5 named Chromium and WebKit
only: Firefox leaked more than they do. The content host now answers `X-DNS-Prefetch-Control: off`: Firefox then
resolves neither hints nor links, even when the page asks for them again, and its own log says so in the suite. The
two others ignore it. Which pages run is still the only answer.

**One way out was not foreseen: Chromium's `<link rel="prerender">`.** The browser fetches the address itself, as a
navigation, and asks no policy of the page or of the shell (`prefetch-src 'none'` and `navigate-to 'none'` change
nothing). **To another server** it carries what the page puts in the address: it belongs to finding 5, and it
remains, since only the engine could stop it. **To the API** it is a GET with the session cookie, which
`SameSite=Lax` lets through, from a page as from any site its reader opens. The request still arrives, and the API
refuses it (`origin_guard.py`, #3139): with the session cookie, what `Sec-Purpose` calls a `prefetch` must be
announced `same-origin` or `none` by `Sec-Fetch-Site`. It is a 403 before the session is read or a route is looked
for, which no cache keeps. `same-site` is refused too: from the host of the pages, the sibling of the console's, the
hint is announced `cross-site` in the frame and `same-site` outside it, and the console calls the API on its own
origin only. Over plain http, where a browser sends no `Sec-Fetch-Site`, the `Referer` must be a console's: a
console opened in advance from the address bar makes its own calls with `Sec-Purpose` and must work. The console's
server has no such gap: its pages read no session, and it relays `/api/v1` with these headers. One case is left, and
it is not a page's: a sibling site's speculation rules are announced `none`, as the address bar is; the policy of a
page stops those rules (finding 12). The hint is silent in a private context and in Playwright's smaller shell, so
the suite runs the whole browser with a profile on disk.

Finding 12 is closed for the rules tried.

## As built (S95-19): a page in the organisation's colours

Asked by the owner on 2026-12-16: a page looked like nothing of the organisation that reads it, since it can ask
nothing and the model chose its colours.

- **The platform writes them in what it serves.** At `/p/`, a `<style>` of CSS variables follows the document's
  doctype (`content/look.py`): `--theme-` and the name of a role of the console's theme (ADR 0064), sixteen of them.
  The policy already allowed an inline style, so no wall moved. The bytes that are kept, their digest, the check of
  it and the download are what they were: the colours are added after the check.
- **They are read when the page is opened**, as `GET /theme` reads them, for the organisation that holds the
  artifact, whoever reads it. A change of theme reaches the pages already written. A theme that cannot be read gives
  the platform's colours: it never keeps a page from opening. Only `#rrggbb` values are written, so a provider's
  mistake cannot add to the document.
- **A page is free.** The style goes first, so a page's own rules win, and a page that names no variable is shown as
  before. The definition of `write_artifact` asks the model for these variables, each with a fallback for the copy a
  person downloads. The names are kept for as long as pages are: a role is added to the list, never renamed.
- **The mode is the console's.** In the frame, `prefers-color-scheme` is the system's, which the person may have
  overridden in the console. The console adds `?mode=light` or `?mode=dark` to the address, the shell hands it to the
  page, and any other query is ignored. It is not signed: it chooses between two sets of colours. Without it both are
  written and the browser chooses. Changing the mode does not reload a page in use.
- **A diagram is drawn with the same colours**, read from the document by the platform's page, since Mermaid computes
  its shades and takes no variable.
- **What a page learns from it**: the organisation's public colours, which `GET /theme` already says to anyone, and
  the mode of the reader's console, which the browser's preference told it in most cases.

## Alternatives discarded

- **Claiming that nothing leaves.** Finding 5: no mechanism exists, and ADR 0010 does not let a prompt stand
  for one. A prelude that deletes `RTCPeerConnection` is undone by a child frame's fresh global.
- **Running every page, taint or not.** The web tools are refused after a file or a restricted read so that
  content does not leave by an address; a page that ran would be that address. (A page written from a connector or a
  ticket is the same address, which this record first missed: "Corrected (S95-15)".)
- **The response's `sandbox` policy alone, on the API's own host.** It does give an opaque origin, and it is
  what an artifact's download relies on today. But one route that loses its header would then be a stored
  script on the host that holds the session; a wall that depends on one header is not two walls.
- **The console as the page's parent, without a shell.** Its `frame-src` allows itself and `blob:`, so a page
  could send requests, without a cookie, to every address of the console and the API.
- **`srcdoc` in a sandboxed frame.** The document inherits the console's policy, whose scripts need a nonce:
  a page's inline script would not run, and loosening the console's policy for it is the opposite of the aim.
- **`allow-same-origin` on a separate origin**, so that a page keeps storage. Storage shared by every page of
  every author on one origin; no page needs it yet.
- **Libraries from a public CDN** (what Claude allows). A request to a third party from every reader, and
  nothing in an isolated network. ADR 0038 already settled it for the editor.
- **Rendering on the server** (Mermaid to SVG, a page to an image). A headless browser in the platform,
  running hostile pages, to patch and to isolate: the reader's browser already has the sandbox.
- **A development server relayed from a sandbox** (Onyx Craft 5.2). ADR 0295 discarded it: its availability is
  a sandbox's, and its script ran on the product's origin.
- **A chart type with its own grammar.** A second language for the model to write and the console to draw,
  for what a page with a chart library already does inside the frame.
