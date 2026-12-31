# 0394 — A phone reports and sends for an app, and decides nothing

- **Status**: proposed, 2026-12-28 (stream S112)
- **Concerns**: `apps/android/phone`, `app_devices`, `app_phone_messages`, the effect `phone.message`, the routes under
  `/me/apps/{org}/{app}/device`; amends [ADR 0193](0193-the-phone-is-a-surface-of-the-platform.md) §1 ("runs nothing
  locally") and [ADR 0194](0194-a-person-s-devices-are-told-by-web-push.md)

## Context

A tradesperson's customers send text messages and call. A missed call at eleven is a lost job at noon. Android lets an
application read incoming messages and the call log, and send a message from the person's own number, with their
permission. A browser does none of it, and an iPhone gives it to no application.

Google Play accepts these permissions only for a few uses, and a customer-relations tool is not one of them for
messages. Outside Google Play, Android asks the person for one more gesture ("restricted settings") from version 15 for
messages. An organisation that manages its phones installs what it wants.

## Decision

1. **An application of its own**, `apps/android/phone`, for the people of apps. It shows the app's web pages (ADR 0391
   point 7) in a web view and adds five things: incoming messages, missed calls, sending, notifications, and an address
   that opens an invitation. The existing application stays what it is.
2. **Two builds of it.** `store` asks for no message or call permission. `direct` asks for them, is signed the same way
   and installed from the partner's page or by device management. What a build cannot do is not offered.
3. **What leaves the phone is chosen on the phone.** Nothing is sent until the person agrees, per kind. Never sent:
   a message from a short code or an alphanumeric sender (banks, codes, deliveries), a message that holds a one-time
   code, a number of the person's own list "Never send" (Android has no private contact, so the application keeps one). The rule runs on the device, and the
   screen that asks shows the last ten messages and what the rule would do with each.
4. **An event is an input, not an instruction.** It opens the work item the manifest says, or adds a message to the one
   that is open for this number. Its text goes into fields, which a prompt carries as data, never into the body.
5. **An approved message is queued for the phone.** The effect `phone.message` has the policy `after_person`
   (ADR 0391 point 7): only a person's decision queues it, once. It writes one row, once per effect, and the
   action waits for evidence, as it does for any effect the outside world must confirm. The phone claims the row, sends,
   and reports. One claim, one device: a phone of the person who pressed Send, never another employee's number. Without one,
   the choice is refused before it is taken.
6. **Doubt is said, and never repeated.** A phone that claimed and did not report before its lease leaves the message
   `in_doubt`: nobody sends it again, and a person decides, as for an outpost (ADR 0149). Sending twice to a customer is
   worse than asking. Until now an effect that waited for evidence and got none ended `failed`, which undoes what came
   before and invites a second try: an effect may now say that silence is a doubt. A report that comes late closes the
   doubt by itself, unless a person closed it first. A message no phone ever claimed is a failure: it did not leave.
7. **The phone decides nothing.** It holds an app session; the decisions are the person's, on the screen, before
   anything reaches the queue. A press covers one text to one number, exactly (ADR 0391 point 7).
8. **An iPhone** opens the same app in the browser, installs it on the home screen, and has everything but messages and
   calls. For those, the simple answers are a second number at an operator that posts them to a trigger, or forwarding a
   screenshot into the app. This is said to the partner before they sell it.
9. **WhatsApp.** A personal account has no interface for this, and reading its notifications gives a piece of what was
   said, without history, and can break at any update: not built. An answer opens WhatsApp with the text ready
   (`wa.me`), which the person sends. A business account goes through the connector of S94-09.

## Consequences

- The `direct` build depends on a gesture Google can make harder. The app must be worth using without it: everything of
  ADR 0391 works in a browser.
- A message is hostile text from a stranger. The guard of prompts applies, no tool is given to the agent that reads it
  beyond what its workflow needs, and what goes out is approved by a person.
- Events are personal data of people who never agreed to anything: kept as long as the work item, exported and
  erased with the project.
