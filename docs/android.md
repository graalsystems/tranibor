# The Android app

The phone is a surface of the platform ([ADR 0193](adr/0193-the-phone-is-a-surface-of-the-platform.md)): a
native app, in `apps/android`, that manages your agents and assistants from a phone. Like the terminal and
the editor it runs nothing locally: every action is a call to the REST contract of the instance you sign in
to, and what it shows is what the API answers.

Android 10 or later (API 29). No Google services are required.

## Three modules

| Module | What it is |
|:--|:--|
| `:shared` | A library for both applications: the transport to an instance, the sealed storage of a credential, the server-sent events. The typed calls stay in each application. |
| `:app` | The application this page describes, `systems.graal.tranibor`. |
| `:phone` | The application of the people of apps ([ADR 0394](adr/0394-a-phone-reports-and-sends-for-an-app-and-decides-nothing.md)), `systems.graal.tranibor.phone`: it opens an app from its invitation ([below](#the-application-of-the-people-of-apps)). Its `store` build asks for no message or call permission, its `direct` build reads [text messages and missed calls](#messages-and-missed-calls-direct-build) once its owner said yes. |

## Install

The app is not on a store. Take the APK of a release, or the one under `app/` in the `tranibor-android` artifact
of a CI run, and install it:

```sh
adb install tranibor-0.1.0.apk
```

or open the file on the phone and allow "Install unknown apps" for the app that opened it.

A release APK is signed with the operator's key. An APK built without that key (any CI run, any local
build) is **unsigned**: Android refuses to install it until it is signed, on purpose, so that nothing looks
official that is not. For a local trial, build the debug variant (`./gradlew installDebug`).

## Sign in

1. Open the app and type the address of your instance (`tranibor.example.com` or `https://tranibor.example.com`).
   Only `https` is accepted: a token on a clear-text link is a stolen token.
2. The app shows a code and a button that opens the instance's device page in the browser. Confirm the code
   there, signed in as yourself (the instance's single sign-on applies).
3. The app stores the token it receives encrypted with a key held in the Android Keystore. The session is
   listed under *Account* in the app and under *My account* in the console; ending it in either place ends it.

When the instance asks for a fresh sign-in (to approve something, ADR 0170), the app opens the same flow with
the freshness flag. The app never keeps a way around it.

## What it does

| Tab | What you do there |
|:--|:--|
| Agents | The organisation's agents with their runtime kind; stop an agent, watch it, star it; chat with a prompt agent (text, streamed). |
| Assistants | Your assistants and conversations; continue one, in text, streamed. |
| Activity | What runs now and what just ended, live; stop a run, a session or a turn. |
| Agents (voice) | A voice agent has a *Talk* button: a spoken conversation, with a live transcript, mute and hang up. |
| Account | Your sessions on this phone and elsewhere; sign out. |

The organisation shown is the one chosen at the top right; a single organisation is chosen for you.

## Talk to a voice agent

Open a voice agent and press *Talk*; the app asks for the microphone the first time. It speaks to the
agent over the realtime socket of [ADR 0080](adr/0080-hosted-prompt-and-voice-agents.md): 16-bit PCM at
24 kHz, the server detects when you speak, and the app never sends `session.update` (the agent owns the
session's configuration).

- Capture uses the phone's echo cancellation and noise suppression, so the speaker does not feed the agent
  back to itself. Speaking over the agent cuts it off at once (barge-in).
- A Bluetooth headset is used when one is connected, a wired one next, the phone's speaker otherwise.
- The session lives in a foreground service with a notification, so it goes on with the screen off or the
  app in the background; *End session* in the notification hangs up.
- If the link drops, the app resumes the same session within 30 seconds, from the last event it read.
- When the session's spending cap or the agent's time limit is reached, the app says so in words ("The
  spending limit of this voice session is reached.") instead of a close code.

## The application of the people of apps

`:phone` shows the web screens of an app (`/a/{org}/{app}`) in a web view and gives the page what a browser
would. It holds the session itself.

### Open an app

- **A link of a named host.** The build names the hosts whose links open the application
  (`-Ptranibor.appHosts=apps.example.com,…` or `TRANIBOR_PHONE_HOSTS`). Each of those hosts serves
  `/.well-known/assetlinks.json`: give the console `TRANIBOR_PHONE_CERT_SHA256`, the SHA-256 of the certificate
  the APK is signed with (`apksigner verify --print-certs`; several separated by commas; in the chart,
  `web.phoneCertSha256`). Without it the address is a 404 and the links open in the browser.
- **Any other host.** *Scan a code* reads a QR code of the invitation's link; the link can also be pasted. With
  one app on the phone the application opens it at once: a long press on its icon, *My apps*, leads to the list
  and to *Add an app*. A long press on an app of the list removes it from the phone.

Before anything is sent to a host a link named, the application shows the host and what it says it is. It then
joins with `client: phone`, keeps the `cha_` credential sealed by a key of the Android Keystore, and sets it
as the cookie of the web view for that app's routes only. It follows no redirect with it.

### What the web view may do

- Load the instance's origin only; any other address is handed to the phone (browser, mail, dialer).
- No file or content access, no mixed content, no third-party cookie, no debugging in a release build.
- Camera and microphone for that origin only, after the system's permission, asked at first use. A photo in a
  form is taken or picked through the system's own screens.
- `window.traniborPhone` (`apps/web/src/lib/apps/native.ts`), given with `addWebMessageListener` to that
  origin and heard from the main frame only. On a web view too old for it there is no bridge: the page then
  signs in as in a browser, and the account screen shows nothing of the phone.

### Notifications

No Google service. The application looks every 15 minutes (Android may delay it when saving battery) and says
that something waits, never what. Where a [UnifiedPush](https://unifiedpush.org) distributor application is
installed, it registers a web push subscription as a browser does, and the notice arrives as it is sent. The
person turns notifications on from the app's account screen.

### Messages and missed calls (`direct` build)

The account screen of an app opens *What leaves this phone*. Nothing leaves before the person switches a kind
on, for that app, and only what arrives after that leaves. An app asks for a kind in its manifest (`phone`);
a kind it does not ask for is not offered.

| Permission | For | Asked |
|:--|:--|:--|
| `RECEIVE_SMS` | each new text message | after a screen that says what for; *Not now* asks nothing |
| `READ_CALL_LOG` | the missed calls | the same |
| `READ_CONTACTS` | the sender's name, optional | the same |
| `RECEIVE_BOOT_COMPLETED` | to start again after a restart | granted at install |
| `SEND_SMS` | sending what a person approved | on *Send from this phone*, after a screen that says the price |
| `READ_PHONE_STATE` | choosing the SIM, optional | on the same screen, on a phone with two SIM slots |

**Restricted settings.** Android 13 and later holds these permissions back from an application installed from a
file until the person allows it: *Settings > Apps > Tranibor Phone > ⋮ > Allow restricted settings*. The screen
shows the steps after a refusal the system asked nothing for. An organisation that manages its phones grants
them itself.

**What stays on the phone.** The rule runs on the phone (`phone/filter/`): a sender that is not a telephone
number of 7 to 15 digits, a text with four to eight digits near a word such as *code* or *password* (English and
French) or written `G-123456`, and the numbers of the person's list *Never send* (matched on their last nine
digits). Hidden numbers are left out. It is a rule of thumb: on the 200 messages written to test it, it keeps
16 that could have left (a door code a customer gives, an appliance's error code) and lets through 8 that
should have stayed (a code with no such word near it, in letters or in words, or in the address of a link).

**RCS.** Chat messages are not text messages: Android gives them to no application, and they do not come.

**What is sent.** The telephone number (E.164, with the SIM's country), the time, the text of a message, and the
contact's name when the contacts may be read. The contacts and the list are never sent. Opening the screen
registers the phone with the app (its model, the application's version, what is switched on).

**What is kept.** One file, sealed by a key of the Android Keystore and in no backup: the last ten messages seen
since the permission (sender and first 80 characters, no text when it holds a code), the events that wait to be
sent (seven days, then dropped and counted), the list *Never send*, and counts. Signing out of an app, or
signing in again, drops what waited for it and switches it off.

**In the background.** A message is taken as it arrives. The call log is watched by a WorkManager request
triggered by its address, and looked at every 15 minutes. Events leave in batches of 50 once there is a
network. A manufacturer's battery saver may stop this work: the screen says when the last check was more than an
hour ago.

**Sending.** *What leaves this phone* leads to *Send from this phone*, offered when the app's manifest asks
`sends` and the phone has a SIM: *Messages you approve leave with your number, at your operator's price*. The
phone claims what the person approved, writes it in a sealed ledger, gives it to Android, and reports. It asks
when the app's page says so, at a push of kind `phone_outbox` (with UnifiedPush) and every 15 minutes.

- A message is given to Android once at most, whatever stops the application: the ledger says `sending` before
  the call, and such a message is never sent again.
- `sent` means the operator took every part, not that it was read. `failed` means no part left. When some parts
  left and others did not, nothing is told: the server's lease makes it a doubt for the person.
- A claimed message not given to Android within 150 seconds is a failure (the server's lease is three minutes).
- Thirty parts in thirty minutes at most: Android asks on the screen beyond it, and counts each part of a long
  message. No message is claimed without room for ten parts.
- Only a telephone number of 7 to 15 digits is sent to: no short code, no code that dials.
- With two SIMs, the one chosen on that screen, else the phone's SIM for messages. When the phone asks each
  time, or the chosen SIM is gone, nothing is claimed.
- The list *Sent by the app* keeps the number, the time and what became of it, 30 days and 100 messages at most.
  The text is dropped once given to Android. Signing in again forgets them.

**Google Play** refuses these permissions for this use: the `direct` build is not published there.

### Not verified

The rules of the web view, the bridge, the sessions and the calls are unit tests on a JVM (Robolectric). No
emulator or phone ran the application: see the rows of S112-54, S112-55 and S112-56 in `docs/plan/status/S112.md` for the gestures
to make on a real one.

## Build

You need JDK 17 and the Android SDK (`ANDROID_HOME`). From the repository root:

```sh
make android-ci            # Android lint, the unit suites, the unsigned release APKs of the three builds
cd apps/android && ./gradlew testDebugUnitTest
```

`tools/android/release.sh` makes the files a release gives for the application of apps ([app-phone.md](app-phone.md)).
The Gradle wrapper is pinned by checksum; the dependencies are in `gradle/libs.versions.toml`. The CI job
`android` runs the same three tasks on every change to the app or to `packages/contracts/openapi.yaml`, keeps
the three APKs (`:app`, `:phone` store and direct) for seven days, fails if the built `store` APK asks for
a message or call permission, and then runs the release of the application of apps without a key (the
`tranibor-phone` artifact).

## Sign a release

The release builds of both applications sign themselves when, and only when, these four variables are set;
otherwise they produce unsigned APKs. The APKs of `:phone` are under its `build/outputs/apk/`, one folder per build.

| Variable | Holds |
|:--|:--|
| `ANDROID_KEYSTORE_BASE64` | the keystore file, base64 on one line (`base64 -w0 release.jks`) |
| `ANDROID_KEYSTORE_PASSWORD` | the keystore's password |
| `ANDROID_KEY_ALIAS` | the alias of the key in it |
| `ANDROID_KEY_PASSWORD` | the key's password |

Create the key once and keep it: an update installs over the previous version only if it is signed with the
same key.

```sh
keytool -genkeypair -v -keystore release.jks -alias tranibor -keyalg RSA -keysize 4096 -validity 9125
```

The two builds of the application of apps are signed and attached by the release workflow, from repository
secrets of the same four names ([app-phone.md](app-phone.md)). The application of this page (`:app`) is not:
build it on a machine that holds the four variables and attach the APK to the release:

```sh
export ANDROID_KEYSTORE_BASE64=$(base64 -w0 release.jks) ANDROID_KEYSTORE_PASSWORD=... ANDROID_KEY_ALIAS=tranibor ANDROID_KEY_PASSWORD=...
(cd apps/android && ./gradlew :app:assembleRelease -Ptranibor.versionName=1.2.3 -Ptranibor.versionCode=10203)
apksigner verify --print-certs apps/android/app/build/outputs/apk/release/app-release.apk
```

## What is not verified

The unit suite covers the client, the sign-in, the stream readers and the parts of the app that hold logic.
The voice session is tested against a fake WebSocket server (state machine, resume, barge-in, caps), the codec and the framing by unit tests. Real audio capture and playback, echo cancellation, Bluetooth routing, the foreground service and the screens have been compiled and linted, not run: no device or emulator took part in this work.
