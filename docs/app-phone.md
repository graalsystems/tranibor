# The phone application of the apps

An [app](apps.md) works in the browser of any phone, and can be put on the home screen. On Android an application
(`apps/android/phone`, [ADR 0394](adr/0394-a-phone-reports-and-sends-for-an-app-and-decides-nothing.md)) adds text
messages, missed calls, sending from the person's number, notifications and the opening of invitation links.
How it works is in [android.md](android.md#the-application-of-the-people-of-apps); this page says what to tell a
customer, then how it is released.

## What leaves the phone, and what does not

Only the build installed from a file (`direct`) reads or sends messages and calls. Nothing is read before the
person allows it on their phone, per app and per kind, and only what arrives afterwards leaves.

| Leaves, once allowed | Stays |
|:--|:--|
| a text message from a telephone number: number, time, text, contact's name if contacts are allowed | messages from short numbers and names (banks, deliveries) |
| a missed call: number, time, name | messages that look like they hold a one-time code |
| what became of a message the person approved | numbers on the person's *Never send* list, hidden numbers |
| the phone's model, the application's version, what is switched on | the contacts, the list itself, chat (RCS) messages |

**Personal messages are not told apart from business ones**: a friend's text leaves like a customer's unless
their number is on *Never send*. The code filter is a rule of thumb that misses some
([android.md](android.md#messages-and-missed-calls-direct-build)). With two apps allowed on one phone, each
receives everything.

## iPhone

The same app opens in Safari and goes on the home screen (**Share**, **Add to Home Screen**). Screens, forms,
dictation and decisions are there. **No application exists for an iPhone, and no message or call is read or
sent**, so a choice that sends by the phone is refused there. For incoming messages, give the business a second
number at an operator that posts them to a [trigger](starting-a-workflow-from-outside.md), or let the person
add a screenshot through a form that takes photos. Say this before you sell it.

## WhatsApp

A personal WhatsApp account is not read, by this application or otherwise, and no button of an app writes to it.

## Texts to give the customer

Adapt them; they describe what the software does and are not legal advice.

**Installing**

> Open the link we sent you and press "Download the application". Open the file. If your phone asks, allow your
> browser to install applications. If a permission is refused later: Settings, Apps, this application, the menu
> at the top right, "Allow restricted settings".

**Before turning messages on**

> If you allow it, the text messages you receive and your missed calls are copied to the business tool run by
> your provider, with the number, the time and the text. Messages from short numbers, and messages that look
> like a one-time code, stay on your phone, but the sorting can make mistakes. Personal messages are copied too:
> add those numbers to "Never send". You can turn this off at any time.

**Before turning sending on**

> Messages you approve in the app leave from your phone, with your number, at your operator's price. They leave
> only after you press the button.

**To the people who write or call** (to put where your customer informs theirs)

> Messages and calls to this number are recorded in the tool we use to answer them. Ask us to see or erase yours.

## Releasing it

`:phone` is released with the platform.

## What a release gives

The release workflow runs `tools/android/release.sh` on the tag and adds to the release's page:

| File | What it is |
|:--|:--|
| `tranibor-phone-store-<version>.apk` | Asks for no message or call permission. |
| `tranibor-phone-direct-<version>.apk` | The build installed from a file: the one the partner's page gives. |
| `tranibor-phone-SHA256SUMS` | The SHA-256 of the two. |

The page lists, per file, its SHA-256 and every permission it asks for, read from the built file with
`aapt2 dump permissions`, and the SHA-256 of the signing certificate. The lists are
`tools/android/permissions-store.txt` and `permissions-direct.txt`: a file that asks for one more or one less
stops the release, so a change of permissions is a change of the list, reviewed with it.

`<version>` is the tag's without its `v`. Android installs an update only over a lower version code, which is
`MAJOR*10000 + MINOR*100 + PATCH`: MINOR and PATCH stay under 100.

The bundle for Google Play (`tranibor-phone-store-<version>.aab`) is made and **not sent** anywhere, nor
attached to the release: it is in the `phone-dist` artifact of the run, kept 90 days.

## What an administrator adds

Without these the release goes on, but **no application is published**: the job `phone application` builds the
files unsigned and warns that the key is missing. In the repository, under *Settings, Secrets and variables,
Actions*:

| Name | Kind | Holds |
|:--|:--|:--|
| `ANDROID_KEYSTORE_BASE64` | secret | the keystore file, base64 on one line (`base64 -w0 release.jks`) |
| `ANDROID_KEYSTORE_PASSWORD` | secret | the keystore's password |
| `ANDROID_KEY_ALIAS` | secret | the alias of the key in it |
| `ANDROID_KEY_PASSWORD` | secret | the key's password |
| `TRANIBOR_PHONE_HOSTS` | variable | the hosts whose invitation links open the application, separated by commas (`apps.example.com`) |

Some of the four secrets without the others fail the job, which names the missing ones. How to make the key is
in [android.md](android.md#sign-a-release). Keep a copy outside the repository: without it no later version
installs over this one.

`TRANIBOR_PHONE_HOSTS` is written into the application (`-Ptranibor.appHosts`). Without it the application
works, and a link opens in the browser; the person scans or pastes it instead.

## What the deployment sets

After a signed release, on the server:

| Setting | Value |
|:--|:--|
| `TRANIBOR_PHONE_APK_URL` | the https address of the `direct` file, the release's or a copy of yours |
| `TRANIBOR_PHONE_APK_SHA256` | its SHA-256, as on the release's page |
| `TRANIBOR_PHONE_APK_VERSION` | its version, `1.2.3` |

All three or none: a half or wrong offer stops the start. In the chart they go in `global.extraEnv`. And the
chart's `web.phoneCertSha256` (the console's `TRANIBOR_PHONE_CERT_SHA256`) takes the certificate's SHA-256
given on the release's page, so that `/.well-known/assetlinks.json` lets the links of the hosts above open
the application.

Then `/a/{org}/{app}/phone` gives the file, with its version and digest, and how to install it. Unset, that
page says that this server offers no application. An application already installed says on its account
screen that a newer version is out; it downloads nothing by itself.

## Google Play

Publishing is the owner's gesture, with its declarations: in the data safety form, none of the message
permissions, which the `store` build does not ask for.

Both builds have one application id, so a phone holds one of them. A file updates an application installed
from the store only if both are signed with the same key: give Google Play **this** key as the app signing key
(Play App Signing, *use your own key*) when the application is first created. With a key Google generates, the
two exclude each other: moving from one to the other means removing the application and signing in again.

## The same, by hand

```sh
export ANDROID_HOME=... ANDROID_KEYSTORE_BASE64=$(base64 -w0 release.jks) ANDROID_KEYSTORE_PASSWORD=... \
  ANDROID_KEY_ALIAS=tranibor ANDROID_KEY_PASSWORD=... TRANIBOR_PHONE_HOSTS=apps.example.com
tools/android/release.sh --version 1.2.3     # writes dist/phone/
```

CI runs the same script without a key on every change to the application (version `0.0.1`, artifact
`tranibor-phone`): the release itself runs on a tag only.

## Not proven

No release was made and no store was touched. Signing with the real key, the upload to a release's page, the
installation on a phone, the restricted-settings steps and App Links need a real release and a real phone.
