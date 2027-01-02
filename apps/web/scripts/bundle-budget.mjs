#!/usr/bin/env node
// Bundle budget: what the browser downloads does not grow without anyone seeing it.
// Read after `next build`: the total size of the JS chunks served and the size of the biggest one.
// The thresholds are wide (measured on 2026-09-25: ~1.2 MB in total) — they catch a dependency
// bundled by mistake, not ten kilobytes.
// 2026-10-16 (S40 integration, batch 1): 1600 -> 1800 kB. The S39 base measured 1599 kB; S40 adds about
// 100 kB of console (vendored CC0 brand icons, memories, agent history and diff, project settings).
import { readdirSync, readFileSync, statSync } from "node:fs";
import { join, relative, sep } from "node:path";
import { runInNewContext } from "node:vm";
import { gzipSync } from "node:zlib";

const NEXT = join(process.cwd(), ".next");
const CHUNKS = join(NEXT, "static", "chunks");
const ROUTES = join(NEXT, "server", "app");
// 2026-10-19 (merge of main 0.18.8): 1800 -> 1850 kB. Main stood at 1650 (S39-22's egress modal, S39-23's
// procedure panel); the union measures 1833 kB.
// 2026-10-20 (S41-22): 1850 -> 1875 kB. Main at ea273dd0 measures 1833 kB; the project's network form and
// its YAML splice (`@lezer/yaml`, already shipped with the policy editor, now in a shared chunk) bring 1854 kB.
// 2026-10-22 (S41-22 rebased on main cfc8a1dd): 1875 -> 1925 kB. S42-07's backends and executors panel
// takes main and S41-22 to 1879 kB; the S41 agent forms (S41-12) bring 1883.
// 2026-10-22 (S42 batch, on main after S41): 1925 -> 1950 kB. The S42 panels (About, instance identity,
// knowledge sources, rights and distillation, organisation branding) land on top of S41's agent forms.
// 2026-10-28 (S47-39, S47-40): 1950 -> 1975 kB. Main at 6fd7eac measures 1939 kB; the built-in agent card,
// the map's timing, group and activity lines and the project's agents table bring 1956.
// 2026-10-29 (S49: the workflow catalogue, the map's actors, workflow and transition-field panels): 1975 ->
// 2025 kB. Main with S47-39/40 measures 1956 kB; with S49 merged on it, 1998 kB.
// 2026-10-29 (S47-17): 2025 -> 2050 kB. The cross-backend review card and the memory re-import action add
// about 26 kB (1956 -> 1982 kB on main at 87ea1831), which would leave the S49 build under 1 kB of headroom.
// 2026-11-02 (#1179): 2050 -> 2075 kB. Main sits at the 2050 kB line; the tracker card's « Filed by » row
// and the regenerated API types tip the total over it by a fraction of a kilobyte.
// 2026-11-03 (S52-06b, on S52-05 and S52-06): 2075 -> 2100 kB. The decision step on the map (S52-06) and its
// calibration card with the demo mode's calibration (S52-06b) measure 2076 kB, 1 kB over the line.
// 2026-11-03 (S52-08): 2100 -> 2150 kB. #1237 put S55-08's icon tiles back, which S52-06b had taken out to fit
// under 2100: main measures 2125 kB, and the routing card's minimum confidence adds 1 kB.
// 2026-11-05 (S57-10): 2150 -> 2175 kB. The run's tool-scripts card, the spend by door and the tool-scripts
// policy card bring main to 2155 kB (CI of #1370), 5 kB over the line.
// 2026-11-06 (C1, D2C): 2175 -> 2200 kB. S58-03's repository settings bring main to the 2175 kB line; the
// received events' and the triggers' `reopened` label tip it over by a fraction of a kilobyte.
// 2026-11-09 (S61): 2200 -> 2225 kB. The typed artifacts' viewers (a diff, a CSV table, key/value pairs, a JSON
// tree, the facts of a ticket) take the console to 2205 kB, with no new dependency.
// 2026-11-09 (S61-18): 2225 -> 2250 kB. Reading docx, pptx and xlsx in the page, by hand and loaded on demand,
// brings 29 kB where a library would bring megabytes.
// 2026-11-10 (S59-14): 2250 -> 2275 kB. S60-03's agent Access tab and the knowledge base page's status banner,
// "who uses it" and source rows take the console to 2253 kB, with no new dependency.
// 2026-11-11 (S63, assistants): 2275 -> 2350 kB. The assistants' screens (catalogue, installation, conversation
// with its stream, memory page, tasks and delegations, the embedded component and its sign-in) take the console
// to 2339 kB, with no new dependency.
// 2026-11-11 (S63 waves E and F): 2350 -> 2375 kB. The memory export and owners' memory, the action's diff, the
// richer configuration forms and the embedded token bring 2350 kB (shared JSX already folded): no headroom left.
// 2026-11-11 (S62-11): 2375 -> 2400 kB. The A2A page of Integrations (four steps, the snippet builder and its
// name list), the Help entry and the "Learn more" links add 19 kB: 2369 kB with the assistants, no new
// dependency. S62-08's CLI page, written the same day, adds 6 kB more: the two together would sit at 2375.
// 2026-11-12 (S65-17a): 2400 -> 2425 kB. Main at cb4d94d4c measures 2383 kB; the Outposts pages (the list, and
// one outpost with its instances and their approval, the enrolment, the keys to pin and the recent calls) and
// their twelve client operations bring 29 kB: 2412 kB, with no new dependency.
// 2026-11-12 (S64-06, S64-07, S64-08): 2425 -> 2450 kB. S64 adds the Activity screen, the agent's stop and the work
// item's stop reason (15 kB), the tokens-and-cost panel (5 kB) and the run's Context card (4 kB): about 24 kB on top
// of main's 2412 kB, with no new dependency.
// 2026-11-12 (S60-07b): 2450 -> 2475 kB. The Composition card now resolves the model, groups the tools by origin and
// links knowledge, skills and memories (a few kB of component and two small libs): 2456 kB, no new dependency.
// 2026-11-12 (S64-09d): 2475 -> 2500 kB. The assistant's Stop, Resume and Tokens and cost panel on its installation
// page, and a conversation turn's assistant and owner on the Activity screen, measured 2451 kB on a main at 2426 kB
// (about 25 kB), on top of S60-07b's 2456 kB; no new dependency.
// 2026-11-12 (agent forks, watch, stars; ADR 0152): no change, 2500 kB. The social bar, the Forks tab and the inbox card
// add about 20 kB to main's 2451 kB (2483 kB measured on the rebased branch).
// 2026-11-14 (S66-41): 2500 -> 2525 kB. The linked accounts (the member's card on My account, the members list with
// verified and declared links, the declare form and the three forge types' icons) measure 2503 kB on main at 2483 kB,
// with no new dependency.
// 2026-11-14 (S66-42): 2525 -> 2550 kB. A member's profile page (the card, access, work and administration
// sections), the avatar with its initials fallback and My account's photo upload measure 2529 kB, with no new
// dependency.
// 2026-11-14 (S66-23): no change, 2550 kB. The installation page's launch bindings and the conversation's launch card
// and started work items measure 2533 kB on the rebased branch, no new dependency.
// 2026-11-14 (S65-26): 2550 -> 2575 kB. The action page's card *What a person found* (the two outcomes, the note,
// the stated result, the record once settled), about 20 kB on top of S66-23's 2533 kB; no new dependency.
// 2026-11-18 (S72-05): 2575 -> 2600 kB. The knowledge source of kind `mcp` (its option, connector list, URI prefix
// and media type fields) tips main's 2575 kB line by a fraction of a kilobyte (CI of #1902); no new dependency.
// 2026-11-18 (S67-27): 2600 -> 2625 kB. The live board (its stream subscription, the cards' running, waiting and failed
// states with the reason of a failure, the lane counts and the ticker) adds about 18 kB to main's 2576 kB; no new
// dependency.
// 2026-11-18 (S67-29): 2625 -> 2650 kB. The workflow's flow view (the stations drawn from the validated graph, the tickets
// travelling between them with CSS transitions and View Transitions, and the wall mode) adds about 28 kB on top of
// S67-27; no new dependency.
// 2026-11-21 (ADR 0206, the paged lists): 2650 -> 2675 kB. Every list of the console reads a page and offers
// "More" (infinite queries, server filters on the pickers): main measures 2656 kB (CI of eb7f34dd), 6 kB over.
// 2026-11-27 (S86-05): 2675 -> 2700 kB. The plugin console (profiles, a server's named instances with their add and
// delete forms, the profile page, and the help and link a schema field can carry) measures 2682 kB in CI, 7 kB over;
// no new dependency.
// 2026-12-01 (connector-types-scale, ADR 0240): 2700 -> 2725 kB. The connector type's projects panel, the list view of
// the connector types and the project filter shared by the enablement panel take main's 2693 kB to 2703 kB; no new
// dependency.
// 2026-12-01 (S63-71): 2725 -> 2750 kB. Main now sits on the 2725 kB line; the admin screen "What Ask can read" (the
// bases with their audience, the Hidden-from-Ask toggle, English and French copy) adds to it; no new dependency.
// 2026-12-02 (S63-56): 2750 -> 2775 kB. Ask on every page (the top-bar field, the panel mounted once in the
// layout with its thread, the discussions-about block) adds about 14 kB over main, which sat on the 2750 kB line.
// 2026-12-02 (S63-63): 2775 -> 2800 kB. The proposal card (plain-words preview, quick cancel reasons, receipts) comes on top
// of Ask on every page; the two together measure above 2775 kB; no new dependency.
// 2026-12-02 (S85-30, ADR 0241): 2800 -> 3650 kB. The whole console's message catalogue: the English one
// (about 376 kB: each sentence now sits under its key, and the key is written again where it is used) ships
// with every page; the French one (about 413 kB) is a chunk of its own, fetched only by a person reading in
// French (`loadCatalogue`), but this total counts every chunk served. Main measured about 2800 kB (S63-63); with it, 3613.
// 2026-12-04 (OR-1204): 3650 -> 3725 kB. The OR-1204 pages (list pages as tables with search, pages and bulk gestures, ADR
// 0265; one search box over the page, ADR 0266; the installed connectors' table; the members list; the outpost install
// page) take main to 3688 kB, measured by the `web` job of pull requests that change no web code (#2663, #2720); main's
// own `web` job is skipped when only other paths change, so the overrun showed only on pull requests. No new dependency.
// 2026-12-04 (S63-78): no change. The Research switch, the suggested and live research cards and the report summary
// bring main with OR-1204's pages to 3696 kB, under this line; no new dependency.
// 2026-12-05 (S63-96): 3725 -> 3750 kB. The proposal phrases of the server (about 35 keys, English and French) and the restricted mark
// are said through the catalogue: the build measures 3725 kB, on the line.
// 2026-12-05 (S63-91): 3750 -> 3775 kB. The readable discussion (the effort chip, the row of actions, the waiting
// bar's sentences, the source list, the code blocks) adds about 25 kB: the build measures 3750 kB. No new dependency.
// 2026-12-06 (S63-102): 3775 -> 3800 kB. The portaled popover's placement (re-placed on scroll and resize) tips the
// build over the line, at 3775 kB; S63-101's time stamps follow in the same space. No new dependency.
// 2026-12-06 (S63-93): no change. The images of a discussion (thumbnail chips, thumbnails in the thread, the viewer)
// add about 6 kB: the build measures 3788 kB with main at #2802, under this line. No new dependency.
// 2026-12-06 (S63-92): 3800 -> 3825 kB. The model chip of the composer (its popover of choosable models, the
// default first) and its catalogue lines add about 12 kB: the build measures 3801 kB with main at fb4fb8e0b. No new dependency.
// 2026-12-06 (inbox-list-and-detail): no change. The inbox as one list and one detail (the classing by need, the
// filters and search, the keyboard, the paged list, one detail per kind of entry) adds about 11 kB: the build
// measures 3812 kB with main at d08e242, under this line. No new dependency.
// 2026-12-06 (S89, PR #2841): 3825 -> 3900 kB. Stream S89's console pages and cards (the personal runner and
// its placement line, relay pairing, passkeys, linked chat accounts, event rules, event proposals, notice
// channels, web push, the triggers' chat connector) and their English and French messages: the `web` job of the
// pull request measured 3876 kB. No new dependency.
// 2026-12-08 (#2717): no change, and 203 kB less. Main measured 3888 kB at 9f07bd9a2, then 3949 kB at
// 86a5f054c once the day's list pages and messages had landed. The chunking at 1 byte
// (`next.config.mjs`: small modules were still copied into two to eight chunks, 26 kB), the catalogue test's list
// of keys out of the French chunk (5 kB) and the French message modules shipped without their keys (ADR 0274,
// `scripts/catalogue-loader.mjs`, 170 kB) bring 86a5f054c to 3746 kB. Lazy loading does not move this total: it counts
// every chunk served, the ones fetched on demand included.
// 2026-12-09 (Next 16.4.6 -> 16.5.0, dependabot #2785): 3900 -> 3925 kB. The framework's own chunks grow by a few
// kilobytes: the build measures 3906 kB, 6 kB over the line, with no change of ours.
// 2026-12-09 (OR-1209, S63-119): 3925 -> 4000 kB. The owner review of 2026-12-09: Library > Plugins as one table
// and a page per plugin, the Identity page's summaries, the audit log's entry page and its renderers by action
// (#2951, #2953, #2954), and Ask's sources (the composer chip, the admin and member tables, #2959), with their
// English and French messages: the build measures 3904 kB with main at 663bb861f. No new dependency.
// 2026-12-12 (T-1, the console on the graal design system): 4000 -> 4050 kB. Main measures 3904 kB; the build on
// `@graalsystems/*` measures 4018 kB, 114 kB more. All of it is `toCss` and `normaliseLegacy` of `@graalsystems/theme`, which
// the browser runs when an organisation's theme replaces the instance's (`lib/served-theme.ts`): they pull in the
// colour science of `@graalsystems/tokens` (the oklch conversions, the derivation formulas and the default colours) in
// one 96 kB chunk. The stylesheet is not counted here, and `geist` (CSS and fonts) left the JS for `@graalsystems/fonts`.
// 2026-12-13 (T-1 merged with main at 9cf0639f1): 4050 -> 4075 kB. Main went from 3904 to 3997 kB (S93's external
// index screens, #3085, among others), 3 kB under its own budget; with the design system the build measures
// 4053 kB. No new dependency in this merge.
// 2026-12-13 (S63-136): 4000 -> 4025 kB. Main sits on the 4000 kB line; a connector's name and link (the link
// component, the "Rename or link" form) and their messages bring the build to 4002 kB. No new dependency.
// 2026-12-13 (org-notice-channels, ADR 0246's amendment): still 4025 kB. Administration > Notifications (one card
// per channel, its set-up form, its test) and its English and French messages: the build measures 4008 kB. No new
// dependency.
// 2026-12-13 (S94-05): 4025 -> 4040 kB. 4030 measured: the editor of a project's and an organisation's notices
// (destinations, rules, a test) and their history, 21 kB for the two pages that share them.
// 2026-12-14 (T-1 merged with main at 342c165ca): 4075 -> 4110 kB. Main's own budget went to 4040 kB for the notices
// (S94-05); with the design system's `toCss` and colour science (about 60 kB) the build measures 4096 kB. No new
// dependency in this merge.
// 2026-12-14 (S89-91, ADR 0297): 4040 -> 4060 kB. 4045 measured: My account's My subscription card (the card, its
// read per organisation, three client operations, its English and French messages), 5 kB. No new dependency; loading
// it on demand would not lower a total that counts every chunk.
// 2026-12-14 (T-1 merged with main at d2abc7602): 4110 -> 4130 kB, the 20 kB main added to its own budget above. The
// build measures 4109 kB: the subscription card and the connector's repository screens came with main. No new
// dependency in this merge.
// 2026-12-14 (S95-03, ADR 0293 and 0295): 4130 -> 4150 kB. 4129 measured on the merge with main: the artifact cards
// and the preview panel of Ask, on the viewers already shipped, with their messages. No new dependency.
// 2026-12-14 (S95-07, ADR 0295 §7 to §11): 4150 -> 4195 kB. 4173 measured on the merge with main: the share dialog (on
// the pickers every form uses), the artifact's own page, what is shared with the person, the organisation's sharing
// card and their English and French messages, 32 kB when they were written. No new dependency.
// 2026-12-15 (S95-15, ADR 0301): 4195 -> 4220 kB. 4202 measured on S95-16 at 4182: the page's frame, the keyboard's
// guard (`lib/kept-focus.ts`), the organisation's setting and their English and French messages. No new dependency:
// the two drawing libraries are not here, see below.
// 2026-12-15 (S89-93, ADR 0303): 4220 -> 4240 kB. 4222 measured on the merge with main: where a person's AI account
// serves, the organisation's switch for it and their English and French messages. No new dependency.
// 2026-12-16 (S56-06): 4240 -> 4280 kB. 4262 measured on the merge with main: a project's triggers and start rules in
// forms instead of JSON (two forms, the try by hand, their English and French messages). No new dependency.
// 2026-12-16 (S56-07): 4280 -> 4310 kB. 4283 measured: an approval condition, a memory profile, a stated result, an
// approver's changes and a candidate's checks in fields instead of JSON, with their messages. No new dependency.
// 2026-12-18: 4310 -> 4340 kB. Main measured 4320 kB on its own at 1f24bd754 (the board and its cards, S96-04/05,
// the partial tests of a step, S99-02, among others), so every web change failed this check; 4321 with a stopped
// ticket's "Start again". No new dependency.
// 2026-12-19 (S102-06, S102-08, S102-09): 4340 -> 4400 kB. Each of the automation's page, its runs and the
// administrators' grants to automations measures 4347 kB on its own on main; together they add about 30 kB of console
// (forms, a grid, run and batch views, their messages). No new dependency.
// 2026-12-19: 4400 -> 4560 kB. Next 16.5.3 and the web's minor updates (#3391, #3405, #3407) take main to 4534 kB on
// their own (CI of 614080fc3), so every web change failed this check; 4539 with the automations setting (S102-10). No
// new dependency of the console's own.
// 2026-12-19, later: 4560 -> 4400 kB again. The 163 kB were not Next: #3405 left a second @codemirror/view (6.44.2
// beside 6.44.3) in the lock, and the editor's view shipped twice. #3413 deduplicated it; main measures 4373 kB.
// 2026-12-20 (S102-21): 4400 -> 4425 kB. The administration's page of its own for automations (a route of its own and
// its entry) measures 4404 kB on main at 7e7d206aa, 4 kB over the line. No new dependency.
// 2026-12-20 (ADR 0338, ADR 0341): 4425 -> 4460 kB. Main reached the budget on its own (4373 kB on 12-19, then the
// schedule as a sentence, S102-13, and the night's console pages); this PR's card of a script change measured 4405 kB.
// The rest of the stack adds the console of a tool offered to groups, its delegation, its run's figures, its replay
// and its way back to the discussion (S102-11/12/16/18/19), about 50 kB of forms and views. No new dependency.
// 2026-12-20 (S90-23): the agent's Contents tab (its view, its messages in both languages, a small YAML writer) adds
// 9 kB on top of the line above: 4460 -> 4470 kB. No new dependency.
// 2026-12-21 (S104-08): 4470 -> 4500 kB. The code sessions' page of the administration, their rows in Activity and
// their two cost groupings, with both languages, measure 4480 kB (+10 kB on the line above). No new dependency.
// 2026-12-21 (S88-10/11): 4500 -> 4510 kB. The knowledge base's health and conflicts cards in both languages (65
// messages each way, keyed by the health line's code) measure 4503 kB. No new dependency.
// 2026-12-21 (ADR 0347): 4510 -> 4520 kB. A project's health card on its overview (its view and its messages in both
// languages) measures 4514 kB on main at ec6c4a0b6 (4507 kB). No new dependency.
// 2026-12-22 (S106-16): 4520 -> 4530 kB. The Library's Models page (its table, its filters in the address and its
// messages in both languages) measures 4527 kB (CI of #3614). No new dependency.
// 2026-12-22 (S106-17): 4530 -> 4545 kB. One model's page of the Library (price, provider, what it can do, data and
// security, where it may be used) measures 4541 kB (CI of #3615). No new dependency.
// 2026-12-22 (S106-18): 4545 -> 4570 kB. The administrator's models page shows and edits a model's facts (the
// attestation form, the tags, the provider's account posture, the sync per provider): 4566 kB (CI of #3616). No new
// dependency.
// 2026-12-22 (S106-19): 4570 -> 4605 kB. The Data classes page of the administration (the rules as sentences and their
// form, the mode, the report) and the data class fields of a connector, an operation, a knowledge base and a project:
// 4602 kB (CI of #3617). No new dependency.
// 2026-12-22 (S106-20): 4605 -> 4625 kB. The pickers that grey a model the data forbids and the vendors' marks added
// to the nine already there; measured with S106-26 on top, which needs no more: 4621 kB (CI of #3619). No new
// dependency.
// 2026-12-22 (S61-20): 4625 -> 4640 kB. The pptx player (full-screen show, presenter view, audience window, speaker
// notes) and its messages in both languages add 11 kB: 4531 kB on main at 5eba95a17 (4520), about 4632 kB here. No
// new dependency.
// 2026-12-22 (S91-33, S91-34, S91-36, OR-1222-knowledge-page, merged in a row): 4640 -> 4675 kB. The product owner's
// console findings of the day (the spaces' tabs, a plugin field's help, the shared side panel, a knowledge base's page
// in tabs with its edit form) measure 4651 kB together on main at 755b85c86. No new dependency.
// 2026-12-22 (S104-23): 4675 -> 4690 kB. The door Code (its page, its card on a work item, its messages in both languages)
// adds about 4 kB (4524 kB on bfd14a401, whose budget was 4520). No new dependency.
// 2026-12-22 (S90-24): 4690 -> 4760 kB. The agent's Contents tab becomes a read-only explorer (a file tree, a code
// viewer with tabs, the "What it is" pane, a quick-open, their messages in both languages): +67 kB measured before the
// S106 stack (4583 kB against 4516 kB on main, CI of #3552), 4689 kB on top of it (4621 kB on main, CI of #3619). About
// 45 kB of it are the grammars the
// viewer loads when a file opens, lazy chunks this total still counts: CodeMirror's stream modes (Python, JSON,
// JavaScript, TypeScript, TOML, shell, Dockerfile) and a Markdown mode of its own, chosen over the Lezer grammars, which
// measured 180 kB (Python 40, JavaScript 80, Markdown 36). One new dependency, `@codemirror/legacy-modes`.
// 2026-12-23 (console-bundle-budget): 4760 -> 4780 kB. Main measures 4767 kB at e4f89e602, over the budget: the
// administration's home (#3675), the procedures' panel (#3695) and the ready items' fold (#3679) were each under it
// when they were checked, on an older main. The network pages (#3688, #3689) bring it to 4772 kB, and the hosts an
// uninstalled connector closes, then each host's last call, to about 4777 kB. No new dependency.
// 2026-12-23 (S107-01, ADR 0353): 4780 -> 4810 kB. A server's own interface in a discussion (its card, the two-way
// bridge with its page, the keyboard kept out of it, their messages in both languages) adds 18 kB: 4785 kB measured on
// 0371c508d, whose console is e4f89e602's, and about 4795 kB with the network pages above. No new dependency.
// 2026-12-24 (S90-25, the owner's decision): 4810 -> 4825 kB. The Contents tab compares two versions (a side-by-side
// view, the tree's change marks, the comparison's model, their messages in both languages): 4821.3 kB measured on a
// normal build of e44010294, whose main measures 4809.8 kB. No new dependency: the line diff is the console's own
// (`lib/diff.ts`).
// 2026-12-24 (S106-30, the owner's decision): 4825 -> 4850 kB. The library's model page (the real model and its alias,
// the verdict by data class, the figures, the four data facts, where it comes from, their messages in both languages)
// adds about 6 kB: 4829 kB measured on a normal build of 7b46ca8b1. No new dependency.
// 2026-12-28 (S106-43 and S106-44, the owner's decision): 4850 -> 4875 kB. A model enabled for some projects and asked
// for (ADR 0384): the administrator's grants and Requests tab, the Library's states, the request dialog and "My
// requests", their messages in both languages. 4856 kB measured on a normal build of 71ea314555. No new dependency.
// 2026-12-30 (#4028, the owner's decision): 4875 -> 4885 kB. Main measures 4873 kB at
// 5d0f079d1, 2 kB under the budget. The administrator's tick box for a search engine that may reuse queries and the
// sentence a member reads in their space, their messages in both languages, add about 2 kB: a little over 4875 kB
// measured by CI on fd808128f5. No new dependency.
// 2026-12-31 (S89-98 and S89-99, proposed: the owner decides by merging it): 4885 -> 4900 kB. Main measures 4878 kB at
// 393c3d638d, 7 kB under the budget. Who answers for a project's work items adds 5 kB (4883 kB), and the account's
// agreement to accept them in advance 9 kB, their messages in both languages: 4892 kB, measured by CI. No new
// dependency.
// 2026-12-30, reviewed 2027-01-01 (S112, batch 2, PROPOSED: the owner decides, by merging this line or not): 4900 ->
// 5000 kB. The partner's pages of customers, updates, use and cost (S112-34, 44, 47), their messages in both languages,
// and the console's frame loaded apart from the apps' (S112-30). About 4991 kB, added up from CI's measures: main 4892,
// batch 1 6, batch 2 93. No new dependency in the console.
// 2026-12-31, reviewed 2027-01-01 (S112-76, PROPOSED: the owner decides, by merging this line or not): 5000 -> 5015 kB.
// My apps, the screen where a member installs and manages an app for themselves, its messages in both languages. About
// 5007 kB, added up from CI's measures. No new dependency.
// 2027-01-02 (TRANIBOR-3, PROPOSED: the owner decides, by merging this line or not): 5015 -> 5020 kB. The page where a
// person declares their Git identity and the notice shown before they approve a merge it signs, their messages in both
// languages: 5017 kB measured by CI on f2803678af, against 5013 kB for #4076, cut from the same main. No new dependency.
const TOTAL_MAX_KB = Number(process.env.BUNDLE_TOTAL_MAX_KB ?? 5020);
// 2026-12-28 (S112-12): what only the pages of an app (`/a/`, ADR 0391) load is measured
// apart, with a budget of its own, and the console's total does not count it. A chunk the console loads too
// (React, the message catalogue) stays in the console's total.
const APP_MAX_KB = Number(process.env.BUNDLE_APP_MAX_KB ?? 300);
// S112-30: what one page under `/a/` downloads at once, the framework included: what a phone waits for.
// Measured with the blocks: 594 kB (185 kB gzip) for the heaviest, the account; 1,350 kB (430 gzip) under the
// console's tree.
const APP_PAGE_MAX_KB = Number(process.env.BUNDLE_APP_PAGE_MAX_KB ?? 650);
const CHUNK_MAX_KB = Number(process.env.BUNDLE_CHUNK_MAX_KB ?? 600);

function* files(dir) {
  for (const entry of readdirSync(dir, { withFileTypes: true })) {
    const path = join(dir, entry.name);
    if (entry.isDirectory()) yield* files(path);
    else if (entry.name.endsWith(".js")) yield path;
  }
}

function* manifests(dir) {
  for (const entry of readdirSync(dir, { withFileTypes: true })) {
    const path = join(dir, entry.name);
    if (entry.isDirectory()) yield* manifests(path);
    else if (/_client-reference-manifest\.js$|^(react-loadable|build)-manifest\.json$/.test(entry.name)) yield path;
  }
}

/** The chunks a file of the build names, as `static/chunks/<name>.js`. */
function named(path) {
  let text = readFileSync(path, "utf8");
  // A client reference manifest is a script that joins a prefix to each name: it is run, then read.
  if (path.endsWith("_client-reference-manifest.js")) {
    const box = {};
    box.globalThis = box;
    runInNewContext(text, box);
    text = JSON.stringify(box.__RSC_MANIFEST);
  }
  return text.match(/static\/chunks\/[\w.~-]+\.js/g) ?? [];
}

/** What the root layout itself loads on demand, by the id the framework gives it: the console's tree. */
function rootLazy() {
  try {
    return new Set(Object.keys(JSON.parse(readFileSync(join(ROUTES, "_not-found/page/react-loadable-manifest.json"), "utf8"))));
  } catch (error) {
    if (error.code !== "ENOENT") throw error;
    return new Set();
  }
}

/** What a page's list of `next/dynamic` names, without the root layout's own. */
function namedOnDemand(path, not) {
  return Object.entries(JSON.parse(readFileSync(path, "utf8")))
    .filter(([id]) => !not.has(id))
    .flatMap(([, entry]) => entry.files.filter((file) => file.endsWith(".js")));
}

/** Every chunk these load: the ones named, and those each of them loads on demand, but from those in `not`. */
function reached(names, not = new Set()) {
  const seen = new Set();
  const left = [...names];
  while (left.length > 0) {
    const path = join(NEXT, left.pop());
    if (seen.has(path)) continue;
    let further;
    try {
      further = named(path);
    } catch (error) {
      if (error.code === "ENOENT") continue;
      throw error;
    }
    seen.add(path);
    if (!not.has(path)) left.push(...further);
  }
  return seen;
}

const app = [];
const console_ = [];
/** What the root layout itself names, on every page: `/_not-found` is the root layout and nothing else. */
const root = [];
/** Each page under /a/, by its address: what its entry names, and everything its manifests name. */
const pages = new Map();
let routes = 0;
try {
  const lazy = rootLazy();
  for (const path of manifests(ROUTES)) {
    routes += 1;
    const route = relative(ROUTES, path).split(sep).join("/");
    const names = named(path);
    (route.startsWith("a/") ? app : console_).push(...names);
    if (route.startsWith("_not-found/")) root.push(...names);
    const page = route.match(/^(a\/.*?)\/page(_client-reference-manifest\.js$|\/)/);
    if (!page) continue;
    const loads = pages.get(page[1]) ?? { atOnce: [], all: [] };
    pages.set(page[1], loads);
    loads.all.push(...(route.endsWith("react-loadable-manifest.json") ? namedOnDemand(path, lazy) : names));
    if (route.endsWith("_client-reference-manifest.js")) loads.atOnce.push(...names);
  }
} catch (error) {
  if (error.code !== "ENOENT") throw error;
}
if (routes === 0 || console_.length === 0) {
  console.error(`no route manifest names a chunk in ${ROUTES}: nothing can be told apart`);
  process.exit(1);
}
const elsewhere = reached(console_);
const onlyApp = new Set([...reached(app)].filter((path) => !elsewhere.has(path)));

let total = 0;
let appTotal = 0;
let biggest = { path: "", kb: 0 };
for (const path of files(CHUNKS)) {
  const kb = statSync(path).size / 1024;
  if (onlyApp.has(path)) appTotal += kb;
  else total += kb;
  if (kb > biggest.kb) biggest = { path, kb };
}
console.log(`JS chunks: ${total.toFixed(0)} kB in total (budget ${TOTAL_MAX_KB}), the biggest ${biggest.kb.toFixed(0)} kB (budget ${CHUNK_MAX_KB}) — ${biggest.path.replace(process.cwd() + "/", "")}`);
console.log(`Only /a/ loads: ${appTotal.toFixed(0)} kB (budget ${APP_MAX_KB}), ${onlyApp.size} chunks`);
// S95-15 (ADR 0301 points 8 and 10): the drawing libraries of a page are not the console's JavaScript. The content
// host serves them, on another site, to the page that names one and to a diagram; they are counted apart, as they
// are committed (`manifest.json`, whose digests the API's tests hold), and none of them may be in a chunk above.
// What a phone downloads for a page under /a/, the chunks it shares with the console included. "At once": what
// the framework starts with and what the route's entry names, which has a limit; "in all": with what may be
// asked for later, both languages included. What the root layout loads later is the console's tree
// (`app/console-root-lazy.tsx`), which a page under /a/ never draws: it is not followed.
let framework = [];
try {
  framework = JSON.parse(readFileSync(join(NEXT, "build-manifest.json"), "utf8")).rootMainFiles ?? [];
} catch (error) {
  if (error.code !== "ENOENT") throw error;
}
function weigh(paths) {
  const chunks = [...paths].map((path) => {
    const bytes = readFileSync(path);
    return { name: relative(CHUNKS, path), kb: bytes.length / 1024, gzip: gzipSync(bytes).length / 1024 };
  });
  chunks.sort((a, b) => b.kb - a.kb);
  const sum = (field) => chunks.reduce((total, chunk) => total + chunk[field], 0).toFixed(0);
  return { chunks, said: `${sum("kb")} kB`, gzip: `(${sum("gzip")} kB gzip)` };
}
const rootChunks = new Set(root.map((name) => join(NEXT, name)));
const heavy = [];
for (const [route, loads] of [...pages].sort()) {
  const atOnce = weigh(new Set([...framework, ...loads.atOnce].map((name) => join(NEXT, name))));
  const all = weigh(reached([...framework, ...loads.all], rootChunks));
  const kb = atOnce.chunks.reduce((total, chunk) => total + chunk.kb, 0);
  if (kb > APP_PAGE_MAX_KB) heavy.push(`budget of a page under /a/ exceeded: /${route} loads ${kb.toFixed(0)} kB at once > ${APP_PAGE_MAX_KB} kB`);
  const biggestThree = all.chunks.slice(0, 3).map((chunk) => `${chunk.name} ${chunk.kb.toFixed(0)} kB`);
  console.log(`A page under /a/, /${route}: ${atOnce.said} at once ${atOnce.gzip}, ${all.said} in all ${all.gzip}; its biggest chunks: ${biggestThree.join(", ")}`);
}
if (pages.size === 0) console.log("No page under /a/ yet.");

const LIBS = join(process.cwd(), "../api/src/tranibor_api/content/libs");
const libraries = readdirSync(LIBS).filter((name) => name.endsWith(".js"));
for (const name of libraries) console.log(`Library of a page, counted apart: ${(statSync(join(LIBS, name)).size / 1024).toFixed(0)} kB — ${name}`);
let failed = false;
for (const line of heavy) { console.error(line); failed = true; }
if (libraries.length === 0) { console.error(`no library found in ${LIBS}`); failed = true; }
if (total > TOTAL_MAX_KB) { console.error(`budget exceeded: ${total.toFixed(0)} kB > ${TOTAL_MAX_KB} kB`); failed = true; }
if (appTotal > APP_MAX_KB) { console.error(`budget of /a/ exceeded: ${appTotal.toFixed(0)} kB > ${APP_MAX_KB} kB`); failed = true; }
if (biggest.kb > CHUNK_MAX_KB) { console.error(`chunk too big: ${biggest.kb.toFixed(0)} kB > ${CHUNK_MAX_KB} kB`); failed = true; }
process.exit(failed ? 1 : 0);
