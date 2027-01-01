# CLI reference

Generated from the CLI itself by `tools/gen_cli_reference.py` — do not edit by hand
(`make docs-cli` regenerates it, a test checks it is current).

## Installing the CLI

The command is `tranibor` (ADR 0226 R5). The former names it kept through 0.33.x (the files, the
command, the profile, the repository's directory) are no longer released, installed or read since
0.34.0: `docs/deployment.md` ("Upgrading to 0.34.0") says what to do with what an earlier install left.

`tranibor` ships as one native, self-contained file per platform: nothing to install first, no
Python, no SDK, no runtime. Each release attaches them to its GitHub release, under names that
do not change between versions, and the API image carries the same files in `/opt/tranibor/cli/`:

| Platform | File |
|:--|:--|
| Linux x86_64 (glibc 2.28 or later: RHEL 8, Debian 10, Ubuntu 18.10 on) | `tranibor-linux-x86_64` |
| Linux arm64 (same) | `tranibor-linux-arm64` |
| macOS, Apple silicon | `tranibor-macos-arm64` |
| macOS, Intel | `tranibor-macos-x86_64` |
| Windows x86_64 | `tranibor-windows-x86_64.exe` |

Beside them, `SHA256SUMS` (each file's digest), `manifest.json` (the version, and each
file's platform, digest and size) and a cosign bundle per file (`<file>.sigstore.json`). Download
one, check it, put it on the PATH. The runner's sums and manifest are `tranibor-outpost-SHA256SUMS` and
`tranibor-outpost-manifest.json`, the desktop app's sums `Tranibor-desktop-SHA256SUMS`: one release holds one
file per name, so each keeps its own.

```sh
curl -fsSLO https://github.com/graalsystems/tranibor/releases/download/v<version>/tranibor-linux-x86_64
curl -fsSLO https://github.com/graalsystems/tranibor/releases/download/v<version>/SHA256SUMS
sha256sum --ignore-missing -c SHA256SUMS          # macOS: shasum -a 256 --ignore-missing -c SHA256SUMS
install -m 0755 tranibor-linux-x86_64 ~/.local/bin/tranibor
tranibor --version
```

On macOS and Linux, Homebrew installs the same file for your platform:

```sh
brew install graalsystems/tap/tranibor
```

The formula ([graalsystems/homebrew-tap](https://github.com/graalsystems/homebrew-tap)) takes each file's
name and digest from the release's `manifest.json` and follows a new release within six hours.

`cosign verify-blob --bundle SHA256SUMS.sigstore.json --certificate-identity
https://github.com/graalsystems/tranibor/.github/workflows/release.yml@refs/tags/v<version>
--certificate-oidc-issuer https://token.actions.githubusercontent.com SHA256SUMS` proves the sums
come from the release workflow. The Windows and macOS files are not yet signed by a platform
vendor (`docs/plan/BLOCKERS.md`): Windows SmartScreen warns, and a macOS browser download needs
`xattr -d com.apple.quarantine tranibor-macos-arm64` once. The first call unpacks the binary into
the user's cache directory (`~/.cache/tranibor`, `~/Library/Caches/tranibor`,
`%LOCALAPPDATA%\tranibor`); later calls start from there.

From a checkout, `make cli-binary` builds the binary of the machine it runs on into `dist/cli/`
(Nuitka; on Linux in the `manylinux_2_28` image, so docker is needed) and `make cli-binary-smoke`
runs the release's smoke test on it. The Python package (`packages/cli`, `uv run tranibor`)
remains the way to work on the CLI itself.

## Profile

The profile lives in `~/.config/tranibor/config.json` (`TRANIBOR_CONFIG` overrides the
path): `api_url`, `token`, `org`. `tranibor login` writes it; `TRANIBOR_API_URL`,
`TRANIBOR_TOKEN` and `TRANIBOR_ORG` are read when no profile exists.

`tranibor workflow validate`, `show` and `push` read `.tranibor/workflow.yaml` when no path is
given.

## Install from your instance

Every Tranibor instance serves the CLI in the exact version it runs, through the console's host:
no Python, no access to GitHub needed. The console shows the command for your system under
Integrations › CLI.

```sh
curl -fsSL https://<your-instance>/cli/install.sh | sh        # Linux, macOS: ~/.local/bin/tranibor
irm https://<your-instance>/cli/install.ps1 | iex             # Windows: %LOCALAPPDATA%\Programs\tranibor
```

The scripts check the binary's sha256 against the instance's manifest
(`/downloads/cli/manifest.json`) and never use sudo; `sh -s -- --prefix DIR` installs into `DIR/bin`.
`tranibor self update` later replaces the binary with the instance's current one. When the CLI
talks to an instance that runs another version, it says so in one line on stderr, at most once a
day (`TRANIBOR_NO_VERSION_CHECK=1` silences it).


## `tranibor a2a`

Start and follow a workflow over the A2A door (an `a2a` token)

### `tranibor a2a cancel`

```text
Usage: tranibor a2a cancel [OPTIONS] {task}

  Stop a task: its work item is stopped, as from the console.

Arguments:
  task <str>  the task id `send` printed  [required]

Options:
  --org <str>    the organisation; the profile's otherwise
  --token <str>  an `a2a` token; the profile's token otherwise, which the door
                 refuses when it is `*`  [env var: TRANIBOR_A2A_TOKEN]
  --json         print the task as the door answers it, for a script
  --help         Show this message and exit.
```

### `tranibor a2a follow`

```text
Usage: tranibor a2a follow [OPTIONS] {task}

  Follow a task to its end, over the stream, opened again when the door cuts
  it (an hour at most).

  Exit 0 completed, 3 failed, 4 canceled. A decision is printed with its URL;
  the task waits for it.

Arguments:
  task <str>  the task id `send` printed  [required]

Options:
  --out <path>   write the artefacts of a completed task in this directory
  --org <str>    the organisation; the profile's otherwise
  --token <str>  an `a2a` token; the profile's token otherwise, which the door
                 refuses when it is `*`  [env var: TRANIBOR_A2A_TOKEN]
  --json         print the task as the door answers it, for a script
  --help         Show this message and exit.
```

### `tranibor a2a get`

```text
Usage: tranibor a2a get [OPTIONS] {task}

  Read a task once: its state, the decision it waits for, its artefacts.

Arguments:
  task <str>  the task id `send` printed  [required]

Options:
  --out <path>   write the artefacts of a completed task in this directory
  --org <str>    the organisation; the profile's otherwise
  --token <str>  an `a2a` token; the profile's token otherwise, which the door
                 refuses when it is `*`  [env var: TRANIBOR_A2A_TOKEN]
  --json         print the task as the door answers it, for a script
  --help         Show this message and exit.
```

### `tranibor a2a send`

```text
Usage: tranibor a2a send [OPTIONS] {skill}

  Start a workflow: a text, fields and files in one message. The message id is
  printed first.

Arguments:
  skill <str>  the skill, `project/skill` as `tranibor a2a skills` lists it
               [required]

Options:
  --text <list[str]>    the request in words, the work item's body
                        (repeatable)
  --field <list[str]>   `key=value` (repeatable), a value read as JSON when it
                        is JSON
  --fields-json <path>  a file holding the fields as one JSON object (`-` for
                        stdin)
  --file <list[str]>    `PATH` or `PATH;type=MEDIA/TYPE`, sent in base64
                        (repeatable)
  --message-id <str>    the idempotency key; by default a digest of the
                        message, so the same command finds the same task
  --title <str>         the work item's title
  --wait                follow the task to its end: exit 0 completed, 3
                        failed, 4 canceled
  --out <path>          write the artefacts of a completed task in this
                        directory
  --org <str>           the organisation; the profile's otherwise
  --token <str>         an `a2a` token; the profile's token otherwise, which
                        the door refuses when it is `*`  [env var:
                        TRANIBOR_A2A_TOKEN]
  --json                print the task as the door answers it, for a script
  --help                Show this message and exit.
```

### `tranibor a2a skills`

```text
Usage: tranibor a2a skills [OPTIONS]

  The workflows this token may start, and the fields each takes (`*` =
  required).

Options:
  --org <str>    the organisation; the profile's otherwise
  --token <str>  an `a2a` token; the profile's token otherwise, which the door
                 refuses when it is `*`  [env var: TRANIBOR_A2A_TOKEN]
  --json         print the task as the door answers it, for a script
  --help         Show this message and exit.
```

### `tranibor activity`

```text
Usage: tranibor activity [OPTIONS]

  What runs in the organisation, as a tree: project, work item, run, with
  status, time, tokens and cost.

  Read-only. `--watch` follows the activity stream; elapsed times move every
  second. `--run ID` shows one run's own steps (the agent's plan, its tool
  calls with state and time, what fills its context); with `--json` they are
  one JSON object for a script (not with `--watch`).

Options:
  -w, --watch       keep the tree live until the stream ends or Ctrl-C
  --project <str>   only this project (its slug)
  --workflow <str>  only the work items born in this workflow
  --agent <str>     only this agent (its slug)
  --kind <str>      run, session, turn or code_session
  --org <str>       the organisation; the profile's otherwise
  --run <str>       one run's steps instead: its plan, tool calls and context
  --json            with --run: one JSON object, nothing drawn
  --help            Show this message and exit.
```

## `tranibor admin`

Platform administration

## `tranibor admin identity`

How people sign in to the instance

### `tranibor admin identity relink`

```text
Usage: tranibor admin identity relink [OPTIONS]

  Plan a change of identity provider (a dry run, ADR 0164): which accounts a
  re-link window moves to the new provider's subject at their first sign-in,
  which it refuses (two accounts, one address), and whether the deployment's
  window (TRANIBOR_OIDC_RELINK_UNTIL) is open. Changes nothing.

Options:
  --issuer <str>  The new provider's issuer; default: the instance's
                  configured one
  --json          The whole plan as JSON
  --help          Show this message and exit.
```

## `tranibor admin secrets`

Sealed connector secrets

### `tranibor admin secrets rewrap`

```text
Usage: tranibor admin secrets rewrap [OPTIONS]

  Re-wrap every sealed secret under the active key, after a key rotation (the
  new key first in TRANIBOR_SECRETS_KEKS, the API restarted). The values are
  not read out nor changed.

Options:
  --help  Show this message and exit.
```

## `tranibor admin templates`

The platform's project templates: read and write their manifests

### `tranibor admin templates get`

```text
Usage: tranibor admin templates get [OPTIONS] {name}

  A template's manifest, as YAML: its latest version, the one a project
  created from it gets.

Arguments:
  name <str>  The template's name  [required]

Options:
  -o, --output <path>  Write the manifest to this file; stdout otherwise
  --help               Show this message and exit.
```

### `tranibor admin templates put`

```text
Usage: tranibor admin templates put [OPTIONS]

  Create or update a template from its manifest: the name and version are the
  manifest's own (`metadata.name`, `metadata.version`). Platform
  administrators only.

Options:
  -f, --file <path>    The manifest, YAML or JSON  [required]
  --publish / --draft  Offer it in the project wizard, or not; the same
                       version keeps its state otherwise
  --repo-url <str>     Where the template's sources live
  --help               Show this message and exit.
```

## `tranibor admin temporal-keys`

An organisation's Temporal data keys: list, rotate, shred (ADR 0225)

### `tranibor admin temporal-keys list`

```text
Usage: tranibor admin temporal-keys list [OPTIONS]

  The organisation's Temporal data keys: id, state, wrapping key, dates.

Options:
  --org <str>  the organisation; the profile's otherwise
  --help       Show this message and exit.
```

### `tranibor admin temporal-keys rotate`

```text
Usage: tranibor admin temporal-keys rotate [OPTIONS]

  A new data key for the organisation's new Temporal payloads; the retired
  ones still open theirs.

Options:
  --org <str>  the organisation; the profile's otherwise
  --help       Show this message and exit.
```

### `tranibor admin temporal-keys shred`

```text
Usage: tranibor admin temporal-keys shred [OPTIONS]

  Destroy every Temporal data key of the organisation: its Temporal payloads
  can never be read again.

  Irreversible. Terminate the organisation's open workflows first: they fail
  their next task.

Options:
  --reason <str>   why, kept in the audit log  [required]
  --confirm <str>  the organisation's slug again; asked for when absent
  --org <str>      the organisation; the profile's otherwise
  --help           Show this message and exit.
```

## `tranibor agent`

Agents: import one from a repository or a file (ADR 0260), export one's definition (ADR 0249)

### `tranibor agent export`

```text
Usage: tranibor agent export [OPTIONS] {slug}

  Write the agent's definition as the platform enforces it: what it can do and
  who approves, what it cannot do and why, what it reads, its bounds and its
  computed autonomy level (ADR 0249). The file is the API's answer as served:
  the document validates against `agent-export.schema.json`.

Arguments:
  slug <str>  The agent's slug.  [required]

Options:
  --project <str>        Resolve it in this project. Without: the version
                         alone.
  --version <int range>  The version (default: the project's, else the
                         latest).  [x>=1]
  --format <str>         json, yaml or markdown (a sheet to read).  [default:
                         json]
  -o, --output <path>    The file to write; `-` prints it. Default:
                         <slug>-v<n>.<ext>.
  --org <str>            The organisation (default: the profile's).
  --help                 Show this message and exit.
```

### `tranibor agent import`

```text
Usage: tranibor agent import [OPTIONS] {source}

  Preview what a repository or a file holds, then apply it item by item. Each
  item goes through its own gate: created, waiting for a second person, or
  refused; a script skill is only listed.

Arguments:
  source <str>  A github.com or gitlab.com repository URL, or a YAML/JSON
                file.  [required]

Options:
  --ref <str>         A branch, a tag or a commit (repository only).
                      [default: HEAD]
  --path <str>        A folder of the repository.
  --item <list[str]>  An item to apply (repeatable). Default: every item with
                      a gate.
  --slug <str>        Override the declared slug (one item).
  --org <str>         The organisation (default: the profile's).
  --dry-run           Preview only, create nothing.
  --help              Show this message and exit.
```

## `tranibor app`

Apps: the screens a plugin ships to its customers (ADR 0391)

### `tranibor app example`

```text
Usage: tranibor app example [OPTIONS] {path}

  Write example data for an app, `examples/apps/<name>.yaml`, from its
  workflows' inputs. In an empty folder, write a first plugin with an app too.
  The example data is not part of the plugin.

Arguments:
  path <dir>  The plugin directory, or an empty one.  [required]

Options:
  --app <str>  Which app, when the plugin ships several.
  --force      Replace the example data already there.
  --help       Show this message and exit.
```

### `tranibor app preview`

```text
Usage: tranibor app preview [OPTIONS] {path}

  Open an app of a plugin in the browser with its example data: no server, no
  account. Saving a file reloads the page; a file that is refused shows its
  errors, with the file and the line. Stop with Ctrl-C. A decision moves the
  example work item in memory only. A screen's own page is served from a
  second port under the platform's policy, and what the browser refuses is
  said here.

Arguments:
  path <dir>  The plugin directory.  [required]

Options:
  --app <str>         Which app, when the plugin ships several.
  --role <str>        Seen by this role (default: the first).
  --language <str>    en or fr (default: the app's own).
  --width <int>       Screen width: 360, 390 or 768.
  --port <int>        Port to listen on; 0 picks a free one.  [default: 0]
  --open / --no-open  Open the browser.  [default: open]
  --help              Show this message and exit.
```

## `tranibor artifacts`

A work item's artefacts, your inbox and a run's diff: list, download, open, compare.

### `tranibor artifacts compare`

```text
Usage: tranibor artifacts compare [OPTIONS] {work_item} {before} {after}

  A unified diff of two revisions of a text artefact (two refs: the API has no
  diff route).

Arguments:
  work_item <str>  the work item's id  [required]
  before <str>     `name@version`  [required]
  after <str>      `name@version`, or `name` for the latest  [required]

Options:
  --help  Show this message and exit.
```

### `tranibor artifacts diff`

```text
Usage: tranibor artifacts diff [OPTIONS] {run_id}

  What a run changed: its files and their patches.

Arguments:
  run_id <str>  the run's id  [required]

Options:
  --json  print the API's summary as JSON
  --help  Show this message and exit.
```

### `tranibor artifacts download`

```text
Usage: tranibor artifacts download [OPTIONS] {work_item} {ref} [path]

  Save an artefact's bytes, exactly as the API served them. An existing file
  is kept without --force.

Arguments:
  work_item <str>  the work item's id  [required]
  ref <str>        `name` for the latest revision, `name@version` for one
                   [required]
  path <path>      where to write; a directory, or the artefact's name

Options:
  --force  overwrite an existing file
  --help   Show this message and exit.
```

### `tranibor artifacts inbox`

```text
Usage: tranibor artifacts inbox [OPTIONS]

  The artefacts your tasks delivered, newest first.

Options:
  --limit <int range>  how many, newest first  [default: 100; 1<=x<=200]
  --json               print the API's list as JSON
  --help               Show this message and exit.
```

### `tranibor artifacts list`

```text
Usage: tranibor artifacts list [OPTIONS] {work_item}

  Every revision of every artefact of a work item.

Arguments:
  work_item <str>  the work item's id  [required]

Options:
  --json  print the API's list as JSON
  --help  Show this message and exit.
```

### `tranibor artifacts open`

```text
Usage: tranibor artifacts open [OPTIONS] {work_item} {ref}

  Open an artefact with the system's viewer, from a temporary copy.

Arguments:
  work_item <str>  the work item's id  [required]
  ref <str>        `name` for the latest revision, `name@version` for one
                   [required]

Options:
  --help  Show this message and exit.
```

### `tranibor ask`

```text
Usage: tranibor ask [OPTIONS] [message]

  Ask an assistant, as one turn of a conversation the platform keeps.

  The answer streams to standard output; the conversation's id, its cost and
  the writes the assistant proposed (with where to confirm them) go to
  standard error. Exit code 0 when the turn completed, 1 otherwise.

Arguments:
  message <str>  what to say; `-` or nothing reads it from standard input

Options:
  -a, --assistant <str>     the assistant's slug; the only one ready for you
                            otherwise
  -c, --conversation <str>  continue this conversation (its id)
  --continue                continue the assistant's most recent conversation
  --about <str>             what the discussion is about: a work item's key
                            (REC-12 or `org:REC-12`) or a project
                            (`org:project`); reuses the most recent open
                            discussion about it, or opens one
  --model <str>             the discussion's model from this turn on, one the
                            organisation allows (`default` goes back to the
                            assistant's); kept for the turns after
  --json                    print one JSON object once the turn ended, nothing
                            while it runs
  --org <str>               the organisation; the profile's otherwise
  --help                    Show this message and exit.
```

### `tranibor chat`

```text
Usage: tranibor chat [OPTIONS]

  The workspace: converse with an assistant, watch what runs, see what waits
  for you.

  One screen of tabs (conversation, activity, projects, decisions, artefacts,
  live), a header of what runs and what waits, and a context pane that follows
  the selection. The keys are in the footer. It needs a terminal; `tranibor
  ask` and `tranibor activity` are the scriptable forms.

Options:
  -a, --assistant <str>     the assistant's slug; the only one ready for you
                            otherwise
  -c, --conversation <str>  resume this conversation (its id)
  --model <str>             the model of the discussions opened here (and of
                            the one resumed), one the organisation allows
                            (`default` goes back to the assistant's)
  --org <str>               the organisation; the profile's otherwise
  --help                    Show this message and exit.
```

## `tranibor cluster`

The cluster the platform is installed on

### `tranibor cluster check`

```text
Usage: tranibor cluster check [OPTIONS]

  What the chart needs, asked of the cluster before installing: exit 1 when
  anything fails.

  Read-only but for one namespace of its own (a NetworkPolicy and three small
  pods), deleted at the end.

Options:
  -f, --values <list[Path]>       the chart's values file(s), as `helm -f`:
                                  the settings below are read from them
  --executor <str>                `global.runner.executor` (default
                                  `agent_sandbox`)
  --runtime-class <str>           `global.runner.runtimeClass`
  --monitoring / --no-monitoring  `monitoring.serviceMonitor` and
                                  `monitoring.alerts` (default on)
  --monitoring-flavour <str>      `monitoring.flavour`: prometheus or
                                  victoriametrics
  --object-store-endpoint <str>   `global.objectStore.endpoint`: probed from a
                                  pod when given
  --gate / --no-gate              `tranibor-
                                  orchestrator.runner.egressGate.enabled`
                                  (default on)
  --gate-target <str>             the egress gate's `target` (default
                                  1.1.1.1:443)
  --gate-deadline <float>         the egress gate's `deadlineSeconds` (default
                                  30)
  --probe-image <str>             the probe pods' image (a mirror where the
                                  nodes cannot pull registry.k8s.io)
                                  [default: registry.k8s.io/e2e-test-
                                  images/agnhost:2.56]
  --read-only                     start no probe pod: the network checks are
                                  then not applicable
  --kubeconfig <str>              the kubeconfig (default: $KUBECONFIG, then
                                  ~/.kube/config)
  --context <str>                 the kubeconfig context (default: its current
                                  one)
  --server <str>                  an API server that needs no credentials,
                                  `kubectl proxy`'s address
  --json                          print the results as JSON
  --help                          Show this message and exit.
```

## `tranibor code`

Open a coding session of your own CLI on a project, or take a work item over (`--item`).

### `tranibor code`

```text
Usage: tranibor code [OPTIONS] COMMAND [ARGS]...

  Open a coding session of your own CLI on a project, or take a work item over
  (`--item`).

Options:
  --item <str>        a work item to take over: its key (FON-123) or id
  --project <str>     the project's slug; the one whose repository this
                      clone's origin names
  --tool <str>        the coding CLI: claude-code or opencode  [default:
                      claude-code]
  --credential <str>  organisation (the organisation's key) or personal (your
                      own lent AI account); when omitted, your lent account if
                      it serves this project, else the organisation's key
  --model <str>       a model the organisation allows; its default otherwise
  --dir <path>        the clone to work in (default: the current directory)
                      [default: .]
  --no-worktree       with --item, switch this clone to the branch instead of
                      a worktree
  --then <str>        with --item, what becomes of it at the end: rerun,
                      resume or keep (no question)
  --no-declare        on your own subscription, do not declare the tokens
                      claude-code reported at the end
  --org <str>         the organisation; the profile's otherwise
  --help              Show this message and exit.

Commands:
  list  Your code sessions, newest first.
```

### `tranibor code list`

```text
Usage: tranibor code list [OPTIONS]

  Your code sessions, newest first.

Options:
  --status <str>  only open, closed, expired, revoked or failed sessions
  --json          print the sessions as a JSON array
  --org <str>     the organisation; the profile's otherwise
  --help          Show this message and exit.
```

## `tranibor decide`

Decide what waits for you: confirm a write, approve an action, answer a step. One at a time.

### `tranibor decide answer`

```text
Usage: tranibor decide answer [OPTIONS] {ID}

  Answer a workflow's question.

Arguments:
  ID <str>  a question of a workflow, by its id  [required]

Options:
  -a, --answer <str>  the answer; asked for when it is not given
  --help              Show this message and exit.
```

### `tranibor decide approve`

```text
Usage: tranibor decide approve [OPTIONS] {ID}

  Confirm a write or a launch, approve a governed action or an approval step:
  one, after seeing it.

Arguments:
  ID <str>  one thing, by its id  [required]

Options:
  --help  Show this message and exit.
```

### `tranibor decide list`

```text
Usage: tranibor decide list [OPTIONS]

  What waits for you across your organisations, newest first (`GET
  /me/pending`).

Options:
  --help  Show this message and exit.
```

### `tranibor decide reject`

```text
Usage: tranibor decide reject [OPTIONS] {ID}

  Refuse a write or a launch, reject a governed action or an approval step:
  one, with a reason.

Arguments:
  ID <str>  one thing, by its id  [required]

Options:
  -r, --reason <str>  why; asked for when it is not given
  --help              Show this message and exit.
```

### `tranibor decide show`

```text
Usage: tranibor decide show [OPTIONS] {ID}

  Show what one thing asks, with its arguments and diff, and decide nothing.

Arguments:
  ID <str>  what waits, by its id  [required]

Options:
  --help  Show this message and exit.
```

## `tranibor demo`

Demonstration data

### `tranibor demo import`

```text
Usage: tranibor demo import [OPTIONS] {project} {file}

  Take a demonstration history (work items, runs, costs, decisions) into a
  project.

  Needs the organisation administrator, on an instance started with
  `TRANIBOR_DEMO_HISTORY_IMPORT=1` outside staging and prod. Everything it
  writes is marked imported; the same file again changes nothing.

Arguments:
  project <str>  The project: `org/slug` or its id.  [required]
  file <path>    A demonstration history, YAML or JSON.  [required]

Options:
  --help  Show this message and exit.
```

### `tranibor demo remove`

```text
Usage: tranibor demo remove [OPTIONS] {project}

  Remove what demonstration history imports wrote into a project, and nothing
  else.

  Only the rows marked imported go: the work items with their runs, requests
  and events, the findings and the cost lines. The import's gate applies (the
  organisation administrator, `TRANIBOR_DEMO_HISTORY_IMPORT=1`, outside
  staging and prod); the removal is audited, and a second one removes nothing.

Arguments:
  project <str>  The project: `org/slug` or its id.  [required]

Options:
  --help  Show this message and exit.
```

## `tranibor dev`

Development environment

### `tranibor dev demo`

```text
Usage: tranibor dev demo [OPTIONS]

  Play the offline demonstration (no service needed).

Options:
  --help  Show this message and exit.
```

### `tranibor dev down`

```text
Usage: tranibor dev down [OPTIONS]

Options:
  --help  Show this message and exit.
```

### `tranibor dev seed`

```text
Usage: tranibor dev seed [OPTIONS]

  Seed the local environment: organisation, demo project, work items.

Options:
  --help  Show this message and exit.
```

### `tranibor dev up`

```text
Usage: tranibor dev up [OPTIONS]

  Bring the development environment up (kind + Tilt).

Options:
  --help  Show this message and exit.
```

## `tranibor findings`

Findings

### `tranibor findings action`

```text
Usage: tranibor findings action [OPTIONS] {finding_id} {action}

Arguments:
  finding_id <str>  [required]
  action <str>      create_ticket|mark_duplicate|dismiss|agent_ready
                    [required]

Options:
  --help  Show this message and exit.
```

### `tranibor findings list`

```text
Usage: tranibor findings list [OPTIONS] {project}

Arguments:
  project <str>  [required]

Options:
  --status <str>
  --help          Show this message and exit.
```

## `tranibor items`

Work items

### `tranibor items accept`

```text
Usage: tranibor items accept [OPTIONS] {item_id}

  Accept a work item offered to you (from your own session, recently signed
  in).

Arguments:
  item_id <str>  [required]

Options:
  --help  Show this message and exit.
```

### `tranibor items action`

```text
Usage: tranibor items action [OPTIONS] {item_id} {action}

Arguments:
  item_id <str>  [required]
  action <str>   pause|resume|stop|rerun_stage|mark_agent_ready  [required]

Options:
  --top-up <float>  rerun_stage: USD granted on top of a spent budget
                    (audited)
  --help            Show this message and exit.
```

### `tranibor items answer`

```text
Usage: tranibor items answer [OPTIONS] {item_id} {answer}

Arguments:
  item_id <str>  [required]
  answer <str>   [required]

Options:
  --help  Show this message and exit.
```

### `tranibor items approve`

```text
Usage: tranibor items approve [OPTIONS] {item_id}

Arguments:
  item_id <str>  [required]

Options:
  --reason <str>
  --help          Show this message and exit.
```

### `tranibor items attach`

```text
Usage: tranibor items attach [OPTIONS] {work_item} {files}...

  Hand files to a work item (what its workflow's `attachments` accepts); a
  step reads them as inputs.

Arguments:
  work_item <str>        the work item's id  [required]
  files... <list[Path]>  the files to hand to it  [required]

Options:
  --json  print the API's list as JSON
  --help  Show this message and exit.
```

### `tranibor items claim`

```text
Usage: tranibor items claim [OPTIONS] {item_id}

  Take charge of a work item nobody took yet.

Arguments:
  item_id <str>  [required]

Options:
  --help  Show this message and exit.
```

### `tranibor items create`

```text
Usage: tranibor items create [OPTIONS] {project}

  File a request in Tranibor (a project with the internal tracker) and start
  its interpreter.

Arguments:
  project <str>  [required]

Options:
  --title <str>        [required]
  --body <str>
  --size <str>         S, M, L or XL
  --no-start           file it without starting the interpreter
  --workflow <str>     the workflow the request is born in; otherwise the
                       project's routing, then its default
  --label <list[str]>  a label (repeatable), read by the routing
  --field <list[str]>  `key=value` (repeatable), validated by the workflow's
                       `inputs`
  --help               Show this message and exit.
```

### `tranibor items files`

```text
Usage: tranibor items files [OPTIONS] {work_item}

  The files handed to a work item, by a person or an application (a step's
  outputs are not listed).

Arguments:
  work_item <str>  the work item's id  [required]

Options:
  --json  print the artefacts as JSON
  --help  Show this message and exit.
```

### `tranibor items list`

```text
Usage: tranibor items list [OPTIONS] {project}

Arguments:
  project <str>  [required]

Options:
  --state <str>
  --help         Show this message and exit.
```

### `tranibor items mine`

```text
Usage: tranibor items mine [OPTIONS]

  What I hold and what is offered to me, the latest change first.

Options:
  --help  Show this message and exit.
```

### `tranibor items reject`

```text
Usage: tranibor items reject [OPTIONS] {item_id}

Arguments:
  item_id <str>  [required]

Options:
  --reason <str>  [required]
  --help          Show this message and exit.
```

### `tranibor items release`

```text
Usage: tranibor items release [OPTIONS] {item_id}

  Let go of a work item you hold or are offered.

Arguments:
  item_id <str>  [required]

Options:
  --reason <str>  why, kept in its history
  --help          Show this message and exit.
```

### `tranibor items show`

```text
Usage: tranibor items show [OPTIONS] {item_id}

  A work item in detail: state, costs, timeline.

Arguments:
  item_id <str>  [required]

Options:
  --help  Show this message and exit.
```

## `tranibor knowledge`

Knowledge bases as code

### `tranibor knowledge apply`

```text
Usage: tranibor knowledge apply [OPTIONS]

  Make a knowledge base match its manifest: create or patch the base, its
  sources, its uploads and its eval set. Idempotent: a second run changes
  nothing.

Options:
  -f, --file <path>  The manifest (YAML).  [required]
  --org <str>        The organisation (default: the profile's).
  --dry-run          Print the plan, change nothing.
  --prune            Also remove the sources and uploads the manifest does not
                     declare.
  --help             Show this message and exit.
```

### `tranibor knowledge eval`

```text
Usage: tranibor knowledge eval [OPTIONS] {slug}

  Run the base's eval set against its index and print recall@5, hit@1 and the
  sections found.

Arguments:
  slug <str>  [required]

Options:
  --org <str>
  --help       Show this message and exit.
```

### `tranibor knowledge sync`

```text
Usage: tranibor knowledge sync [OPTIONS] {slug}

  Sync every source of a base now.

Arguments:
  slug <str>  [required]

Options:
  --org <str>
  --help       Show this message and exit.
```

### `tranibor live`

```text
Usage: tranibor live [OPTIONS]

  Watch a workflow's flow: its stations, the items parked in them, and the
  ones that move.

  Stations from left to right, side states (rejections, retries, waits) below,
  each item a token coloured by what it is doing: blue runs, amber waits for a
  person, red failed (with why). A token that changes station travels along
  its arrow. Enter opens an item, q quits. It needs a terminal, and writes
  nothing; `tranibor activity` is the scriptable form.

Options:
  -p, --project <str>   the project's slug; the only one of the organisation
                        otherwise
  -w, --workflow <str>  the workflow's name; the project's default otherwise
  --org <str>           the organisation; the profile's otherwise
  --no-motion           no spinner and no travelling token (also
                        TRANIBOR_NO_MOTION, and NO_COLOR)
  --help                Show this message and exit.
```

## `tranibor local`

Run Tranibor on this computer: one person's own installation, started with Docker or Podman.

### `tranibor local backup`

```text
Usage: tranibor local backup [OPTIONS]

  Save the database and the object store (never a secret): a manifest first, a
  completion marker last.

Options:
  --data-dir <path>  The data directory (default: $TRANIBOR_DATA_DIR, else the
                     OS's own place).
  --to <path>        Where to write it (default: `backup_dir`, else
                     <data>/backups).
  --nightly          For a timer: do nothing when a complete backup is under
                     20 hours old.
  --prove            Then restore its database into a scratch one and find a
                     finished work item.
  --schedule         Print what runs this every night; nothing is made or
                     installed.
  --help             Show this message and exit.
```

### `tranibor local doctor`

```text
Usage: tranibor local doctor [OPTIONS]

  Check the engine, the data directory, the secrets and the release source;
  exits 1 on a failed check.

  An old backup, or one on the data's own disk, is shown as a failed
  `backup.*` check and is a warning: it does not change the exit code.

Options:
  --json             Print the document `local-status.schema.json` describes.
  --data-dir <path>  The data directory (default: $TRANIBOR_DATA_DIR, else the
                     OS's own place).
  --help             Show this message and exit.
```

### `tranibor local down`

```text
Usage: tranibor local down [OPTIONS]

  Stop the stack. Its volumes (database, object store) stay; `down` never
  removes data.

Options:
  --data-dir <path>  The data directory (default: $TRANIBOR_DATA_DIR, else the
                     OS's own place).
  --help             Show this message and exit.
```

### `tranibor local init`

```text
Usage: tranibor local init [OPTIONS]

  Write the data directory: secrets.env (mode 0600), the owner key pair. Never
  overwrites what exists.

Options:
  --data-dir <path>   The data directory (default: $TRANIBOR_DATA_DIR, else
                      the OS's own place).
  --email <str>       The owner's address (asked when omitted).
  --port <int range>  The console's loopback port.  [default: 8700;
                      1024<=x<=65535]
  --help              Show this message and exit.
```

### `tranibor local logs`

```text
Usage: tranibor local logs [OPTIONS] [service]

  The stack's logs.

Arguments:
  service <str>  One service (default: all).

Options:
  -f, --follow
  --tail <int>       Lines per service.  [default: 200]
  --data-dir <path>  The data directory (default: $TRANIBOR_DATA_DIR, else the
                     OS's own place).
  --help             Show this message and exit.
```

### `tranibor local open`

```text
Usage: tranibor local open [OPTIONS]

  Sign an owner ticket (60 seconds, single use) and open the console on the
  loopback door.

Options:
  --print-url        Print the URL instead of opening a browser.
  --json             Print the document `local-status.schema.json` describes.
  --data-dir <path>  The data directory (default: $TRANIBOR_DATA_DIR, else the
                     OS's own place).
  --help             Show this message and exit.
```

## `tranibor local relay`

Reach this installation from your phone, through a relay that passes TLS through unread.

### `tranibor local relay disable`

```text
Usage: tranibor local relay disable [OPTIONS]

  Stop the relay agent and the relay door, forget the agent's key, and go back
  to the loopback URL.

Options:
  --data-dir <path>  The data directory.
  --timeout <float>  Seconds to wait for the stack.  [default: 300.0]
  --help             Show this message and exit.
```

### `tranibor local relay enable`

```text
Usage: tranibor local relay enable [OPTIONS]

  Pair this installation with a relay and set its public URL to the name the
  relay draws for it.

Options:
  --relay <str>      The relay's own host, https://<host>. No default: a relay
                     is named, never assumed.  [env var: TRANIBOR_RELAY_URL]
  --data-dir <path>  The data directory.
  --timeout <float>  Seconds to wait for the stack.  [default: 300.0]
  --help             Show this message and exit.
```

### `tranibor local relay status`

```text
Usage: tranibor local relay status [OPTIONS]

  Whether this installation is paired with a relay, under which name, or
  waiting for the owner's code.

Options:
  --data-dir <path>  The data directory.
  --json             Print the `relay` object of the status document.
  --help             Show this message and exit.
```

### `tranibor local restore`

```text
Usage: tranibor local restore [OPTIONS] [stamp]

  Put a backup back, replacing the database and the object store. Needs the
  same secrets.env.

Arguments:
  stamp <str>  A backup's name (default: the newest complete one).

Options:
  --data-dir <path>  The data directory (default: $TRANIBOR_DATA_DIR, else the
                     OS's own place).
  --to <path>        The backups' directory.
  --list             List the backups and exit.
  --yes              Replace this installation's data with the backup's.
  --help             Show this message and exit.
```

## `tranibor local runner`

The personal runner beside the stack.

### `tranibor local runner login`

```text
Usage: tranibor local runner login [OPTIONS] [VENDOR]

  Sign the runner in to a vendor: the runner reads the token from STANDARD
  INPUT, this command never.

  Run `claude setup-token`, then paste what it prints when asked. There is no
  option for the token.

Arguments:
  VENDOR <str>  The vendor: `claude`.

Options:
  --data-dir <path>  The data directory (default: $TRANIBOR_DATA_DIR, else the
                     OS's own place).
  --help             Show this message and exit.
```

### `tranibor local status`

```text
Usage: tranibor local status [OPTIONS]

  The stack, its services and the runner.

Options:
  --json             Print the document `local-status.schema.json` describes.
  --data-dir <path>  The data directory (default: $TRANIBOR_DATA_DIR, else the
                     OS's own place).
  --help             Show this message and exit.
```

### `tranibor local up`

```text
Usage: tranibor local up [OPTIONS]

  Start this CLI's own bundle, wait until it is healthy, then enrol and start
  the runner.

Options:
  --data-dir <path>       The data directory (default: $TRANIBOR_DATA_DIR,
                          else the OS's own place).
  --timeout <float>       Seconds to wait for the stack to be healthy.
                          [default: 300.0]
  --runner-binary <path>  A runner binary to use instead of the stack's
                          download (same manifest check).
  --no-runner             Start the stack only: fetch, enrol and start no
                          runner.
  --help                  Show this message and exit.
```

### `tranibor login`

```text
Usage: tranibor login [OPTIONS]

  Sign in as yourself with your browser: you approve in the console, the CLI
  holds a session of yours.

  That session is listed under My account (`/account`) and ending it there
  signs the CLI out; `tranibor logout` ends it too. Nothing is printed that
  could be reused. With `--token`, an API token is saved instead (it is not a
  session of yours; the CLI cannot issue the first token, `tokens create`
  itself needs one: get it from the console, under My account, then pass it
  with `--token`).

Options:
  --api-url <str>           The instance's address (default: the profile's or
                            TRANIBOR_API_URL, else asked)
  --token <str>             An API token to save instead of signing in with
                            your browser (scripts, CI)
  --org <str>               Default organisation slug (else --org per command
                            or TRANIBOR_ORG)
  --fresh                   Make the console sign you in again at your
                            identity provider first
  --browser / --no-browser  Open the approval page in your browser  [default:
                            browser]
  --help                    Show this message and exit.
```

### `tranibor logout`

```text
Usage: tranibor logout [OPTIONS]

  End this CLI's session on the server (it also disappears from My account)
  and forget it here.

Options:
  --help  Show this message and exit.
```

## `tranibor machines`

Applications that call the A2A door under their own name

### `tranibor machines create`

```text
Usage: tranibor machines create [OPTIONS] {project} {slug}

  Create an account an application calls the A2A door under. It never takes a
  decision.

Arguments:
  project <str>  [required]
  slug <str>     [required]

Options:
  --display-name <str>    what people read; the slug otherwise
  --writes-per-day <int>  the application's own daily budget, 500 by default
  --help                  Show this message and exit.
```

### `tranibor machines list`

```text
Usage: tranibor machines list [OPTIONS] {project}

  A project's applications and their tokens, never a token's value.

Arguments:
  project <str>  [required]

Options:
  --help  Show this message and exit.
```

### `tranibor machines remove`

```text
Usage: tranibor machines remove [OPTIONS] {project} {slug}

  End the application: its tokens stop working at once, and its name is not
  reused.

Arguments:
  project <str>  [required]
  slug <str>     [required]

Options:
  --help  Show this message and exit.
```

### `tranibor machines revoke`

```text
Usage: tranibor machines revoke [OPTIONS] {project} {slug} {token_id}

  Revoke one of the application's tokens.

Arguments:
  project <str>   [required]
  slug <str>      [required]
  token_id <str>  [required]

Options:
  --help  Show this message and exit.
```

### `tranibor machines token`

```text
Usage: tranibor machines token [OPTIONS] {project} {slug}

  Issue an `a2a` token for the application. The secret is shown HERE, once.

Arguments:
  project <str>  [required]
  slug <str>     [required]

Options:
  --name <str>             [required]
  --expires-in-days <int>  365 at most  [default: 90]
  --help                   Show this message and exit.
```

## `tranibor orgs`

Organisations

### `tranibor orgs create`

```text
Usage: tranibor orgs create [OPTIONS] {slug}

  Create an organisation (requires being an admin of an organisation already).

Arguments:
  slug <str>  [required]

Options:
  --name <str>
  --help        Show this message and exit.
```

### `tranibor orgs list`

```text
Usage: tranibor orgs list [OPTIONS]

Options:
  --help  Show this message and exit.
```

## `tranibor outposts`

Outposts: places that only dial out to the platform, and their instances

### `tranibor outposts approve`

```text
Usage: tranibor outposts approve [OPTIONS] {slug} {instance}

  Approve a pending instance against the fingerprint its daemon printed.

  The API takes an approval from a person's session that carries a recent
  sign-in, and refuses an API token (403). The CLI signs in with a token: this
  command is therefore refused, and prints the API's refusal as it is. Approve
  the instance in the console, under Administration → Outposts.

Arguments:
  slug <str>      [required]
  instance <str>  the instance's id, as `tranibor outposts instances` shows it
                  [required]

Options:
  --fingerprint <str>  the fingerprint `tranibor-outpost enrol` printed on the
                       outpost's machine, as read there  [required]
  --org <str>          the organisation; the profile's otherwise
  --help               Show this message and exit.
```

### `tranibor outposts calls`

```text
Usage: tranibor outposts calls [OPTIONS] {slug}

  The recent calls routed to the outpost, newest first: their state and the
  code of a refusal.

  Digests only: the platform keeps no arguments and no result of a call. One
  page at a time: `--cursor` reads the older calls, down to the oldest one.

Arguments:
  slug <str>  [required]

Options:
  --state <str>   pending, claimed, answered, refused, expired, timed_out or
                  in_doubt
  --limit <int>   how many calls to read, 200 at most  [default: 50]
  --cursor <str>  where the previous page stopped
  --org <str>     the organisation; the profile's otherwise
  --help          Show this message and exit.
```

### `tranibor outposts cancel-token`

```text
Usage: tranibor outposts cancel-token [OPTIONS] {slug} {enrolment}

  Cancel an enrolment token that enrolled nothing: from now on it enrols no
  instance.

  A token that already enrolled an instance is not cancelled (409
  `enrolment_used`): revoke that instance instead (`tranibor outposts revoke-
  instance`).

Arguments:
  slug <str>       [required]
  enrolment <str>  the token's id, as `tranibor outposts tokens` shows it
                   [required]

Options:
  --org <str>  the organisation; the profile's otherwise
  --help       Show this message and exit.
```

### `tranibor outposts create`

```text
Usage: tranibor outposts create [OPTIONS] {slug}

  Create an outpost of the organisation, with no instance yet.

  An instance comes from an enrolment token (`tranibor outposts token`) and a
  person's approval. Refused while the deployment keeps outposts switched off.

Arguments:
  slug <str>  [required]

Options:
  --display-name <str>  what people read; the slug otherwise
  --org <str>           the organisation; the profile's otherwise
  --help                Show this message and exit.
```

### `tranibor outposts delete`

```text
Usage: tranibor outposts delete [OPTIONS] {slug}

  Delete a revoked outpost, with its instances and what is left of its calls.

  Refused while connectors still route to it (`tranibor outposts show` names
  them), and while it is not revoked.

Arguments:
  slug <str>  [required]

Options:
  --org <str>  the organisation; the profile's otherwise
  --help       Show this message and exit.
```

### `tranibor outposts instances`

```text
Usage: tranibor outposts instances [OPTIONS] {slug}

  The outpost's instances, pending ones first, each with the fingerprint of
  its signing key.

Arguments:
  slug <str>  [required]

Options:
  --org <str>  the organisation; the profile's otherwise
  --help       Show this message and exit.
```

### `tranibor outposts list`

```text
Usage: tranibor outposts list [OPTIONS]

  The organisation's outposts: status, instances and presence.

Options:
  --org <str>  the organisation; the profile's otherwise
  --help       Show this message and exit.
```

### `tranibor outposts pause`

```text
Usage: tranibor outposts pause [OPTIONS] {slug}

  Pause the outpost: nothing more is handed to it, and what its instances hold
  may finish.

  This is how a healthy outpost is held or retired; `revoke` answers a key
  that may be stolen.

Arguments:
  slug <str>  [required]

Options:
  --org <str>  the organisation; the profile's otherwise
  --help       Show this message and exit.
```

### `tranibor outposts resume`

```text
Usage: tranibor outposts resume [OPTIONS] {slug}

  Resume a paused outpost.

Arguments:
  slug <str>  [required]

Options:
  --org <str>  the organisation; the profile's otherwise
  --help       Show this message and exit.
```

### `tranibor outposts revoke`

```text
Usage: tranibor outposts revoke [OPTIONS] {slug}

  Revoke the outpost and every instance of it. This is final.

  Nothing its instances had in flight is taken, and a write among it ends in
  doubt. Connectors that route to it are refused until they are routed
  elsewhere.

Arguments:
  slug <str>  [required]

Options:
  --org <str>  the organisation; the profile's otherwise
  --help       Show this message and exit.
```

### `tranibor outposts revoke-instance`

```text
Usage: tranibor outposts revoke-instance [OPTIONS] {slug} {instance}

  Revoke one instance of the outpost, pending or approved. This is final.

  The outpost's epoch moves: nothing in flight at the outpost is taken, from
  this instance or another. Its key does not come back for as long as the
  outpost exists.

Arguments:
  slug <str>      [required]
  instance <str>  the instance's id, as `tranibor outposts instances` shows it
                  [required]

Options:
  --org <str>  the organisation; the profile's otherwise
  --help       Show this message and exit.
```

### `tranibor outposts show`

```text
Usage: tranibor outposts show [OPTIONS] {slug}

  One outpost, and the door's keys to pin in its policy file.

Arguments:
  slug <str>  [required]

Options:
  --org <str>  the organisation; the profile's otherwise
  --help       Show this message and exit.
```

### `tranibor outposts token`

```text
Usage: tranibor outposts token [OPTIONS] {slug}

  Issue an enrolment token for one instance of the outpost. The token is shown
  HERE, once.

  Single use, valid 15 minutes at most. It is printed with what the outpost's
  operator needs: the lines of the policy file (the door's origin and the
  door's keys to pin) and the `tranibor-outpost enrol` command to run there.
  The instance it enrols is born pending, and is handed nothing until a person
  approves it in the console.

Arguments:
  slug <str>  [required]

Options:
  --expires-in-minutes <int>  how long the token lives: 1 to 15 minutes, 15 by
                              default
  --org <str>                 the organisation; the profile's otherwise
  --help                      Show this message and exit.
```

### `tranibor outposts tokens`

```text
Usage: tranibor outposts tokens [OPTIONS] {slug}

  The enrolment tokens of the outpost that can still enrol an instance, newest
  first.

  Never a token itself: the platform keeps its digest only. An instance names
  the token it enrolled with (`tranibor outposts instances`).

Arguments:
  slug <str>  [required]

Options:
  --org <str>  the organisation; the profile's otherwise
  --help       Show this message and exit.
```

## `tranibor plugin`

Plugins: validate, pack and index them (ADR 0093)

### `tranibor plugin index`

```text
Usage: tranibor plugin index [OPTIONS] {directory}

  Write a source index (plugin-index.schema.json) for every plugin under
  DIRECTORY, located either in an OCI repository or in a git commit.

Arguments:
  directory <dir>  A directory whose subdirectories are plugins.  [required]

Options:
  -o, --output <path>     The index to write (index.yaml).  [required]
  --oci-repository <str>  Plugins are published as
                          <repository>/<name>:<version>.
  --git-url <str>         Plugins are read from this repository.
  --git-commit <str>      The commit (40 hex characters) they are read at.
  --git-path <str>        Where DIRECTORY sits in the repository, e.g.
                          plugins.
  --help                  Show this message and exit.
```

### `tranibor plugin pack`

```text
Usage: tranibor plugin pack [OPTIONS] {directory}

  Validate, then write a reproducible archive of the declared files only
  (plugin.yaml, README.md and LICENSE when present, and what `contents`
  names): sorted entries, time 0, owner 0. The same files always give the same
  bytes, and the printed digest is the one an index records.

Arguments:
  directory <dir>  The plugin directory.  [required]

Options:
  -o, --output <path>  The archive to write (.tar.gz).  [required]
  --help               Show this message and exit.
```

### `tranibor plugin validate`

```text
Usage: tranibor plugin validate [OPTIONS] {path}

  Check a plugin and everything it ships; print its name, version and content
  digest. Only what plugin.yaml declares is read: a server's source or a .venv
  beside it is ignored. A profile it declares is checked against its schema,
  and a server that implements a profile is checked against it.

Arguments:
  path <path>  A plugin directory or a packed .tar.gz.  [required]

Options:
  --profiles-from <list[Path]>  A plugin directory, or a directory of them,
                                whose profiles a server of this plugin
                                implements (ADR 0224); repeat it. Without it,
                                those profiles are not checked, and it says
                                so.
  --help                        Show this message and exit.
```

## `tranibor projects`

Projects

### `tranibor projects create`

```text
Usage: tranibor projects create [OPTIONS] {slug}

  Create a project; `--template` then starts the provisioning.

  Without `--repo`, the project has no repository (ADR 0012): the agent works
  in an empty directory, and requests are filed with `tranibor items create`.

Arguments:
  slug <str>  [required]

Options:
  --repo <str>              URL of the application repository (optional: work
                            without code has none)
  --name <str>
  --template <str>
  --org <str>
  --language <str>          [default: python]
  --default-workflow <str>  The workflow tickets go to when no routing rule
                            picks one; it must be one the project has once its
                            template is in (refused otherwise). Absent, the
                            template's default
  --tracker <str>           `internal`: requests are filed in Tranibor.
                            Without `--repo` the default is `internal`; with
                            `--repo` it is written only when given
  --help                    Show this message and exit.
```

### `tranibor projects list`

```text
Usage: tranibor projects list [OPTIONS]

Options:
  --org <str>
  --help       Show this message and exit.
```

### `tranibor projects provision`

```text
Usage: tranibor projects provision [OPTIONS] {project}

  Start (or restart) the provisioning, and follow it live with `--follow`.

Arguments:
  project <str>  [required]

Options:
  --follow
  --help    Show this message and exit.
```

### `tranibor projects readiness`

```text
Usage: tranibor projects readiness [OPTIONS] {project}

  What the project still lacks to run, and who can fix each item. Exits 1
  while something is to do.

Arguments:
  project <str>  [required]

Options:
  --help  Show this message and exit.
```

## `tranibor runs`

Runs

### `tranibor runs diff`

```text
Usage: tranibor runs diff [OPTIONS] {run_id}

Arguments:
  run_id <str>  [required]

Options:
  --help  Show this message and exit.
```

### `tranibor runs list`

```text
Usage: tranibor runs list [OPTIONS] {item_id}

Arguments:
  item_id <str>  [required]

Options:
  --help  Show this message and exit.
```

### `tranibor runs tail`

```text
Usage: tranibor runs tail [OPTIONS] {run_id}

  Follow a run's ACP journal live (SSE).

Arguments:
  run_id <str>  [required]

Options:
  --help  Show this message and exit.
```

## `tranibor self`

The CLI itself: keep it in step with the instance

### `tranibor self update`

```text
Usage: tranibor self update [OPTIONS]

  Replace this CLI with the instance's own build, for this OS and processor.

  The binary comes from the instance (`/downloads/cli/`), in the version it
  runs, and is checked against the sha256 of its manifest before it replaces
  the running one in a single rename. A CLI installed from Python packages has
  no binary to replace: upgrade the package, or install the binary with the
  instance's install script.

Options:
  --api-url <str>  The instance to update from (default: the profile's)
  --path <path>    The binary to replace (default: the running one)
  --force          Download even when the versions are the same
  --help           Show this message and exit.
```

## `tranibor tokens`

API tokens

### `tranibor tokens create`

```text
Usage: tranibor tokens create [OPTIONS]

  Issue an API token for the caller. The secret is shown HERE, once.

Options:
  --name <str>             [required]
  --expires-in-days <int>  [default: 90]
  --scope <list[str]>      `*` (REST API and CLI, the default), `mcp:read` /
                           `mcp:write` / `mcp:admin` (MCP gate; `mcp:admin`
                           adds the administration tools), or `a2a` (A2A door)
  --project <str>          `org:slug`: limits an MCP or A2A token to one
                           project
  --help                   Show this message and exit.
```

### `tranibor tokens list`

```text
Usage: tranibor tokens list [OPTIONS]

Options:
  --help  Show this message and exit.
```

### `tranibor tokens revoke`

```text
Usage: tranibor tokens revoke [OPTIONS] {token_id}

Arguments:
  token_id <str>  [required]

Options:
  --help  Show this message and exit.
```

### `tranibor whoami`

```text
Usage: tranibor whoami [OPTIONS]

  Show the current user and their roles.

Options:
  --help  Show this message and exit.
```

## `tranibor workflow`

Workflows

### `tranibor workflow list`

```text
Usage: tranibor workflow list [OPTIONS] {project}

  A project's workflows: the active version of each, the default, the open
  work items.

Arguments:
  project <str>  [required]

Options:
  --help  Show this message and exit.
```

### `tranibor workflow push`

```text
Usage: tranibor workflow push [OPTIONS] {project} [path]

  Publish the next version of a workflow, under the name its `metadata.name`
  gives.

  The project's other workflows do not move, and a work item in progress
  finishes on its version.

Arguments:
  project <str>  [required]
  path <path>    [default: .tranibor/workflow.yaml]

Options:
  --base-version <int>  the active version you read: 409 if another one
                        replaced it
  --help                Show this message and exit.
```

### `tranibor workflow show`

```text
Usage: tranibor workflow show [OPTIONS] [path]

  Show the workflow: states, transitions, a Mermaid diagram, or the process in
  plain words.

Arguments:
  path <path>  [default: .tranibor/workflow.yaml]

Options:
  --mermaid
  --process  each transition in plain words
  --help     Show this message and exit.
```

### `tranibor workflow templates`

```text
Usage: tranibor workflow templates [OPTIONS]

Options:
  --help  Show this message and exit.
```

### `tranibor workflow validate`

```text
Usage: tranibor workflow validate [OPTIONS] [path]

  Validate a workflow. Without `--remote`, the validation is local and
  offline.

Arguments:
  path <path>  [default: .tranibor/workflow.yaml]

Options:
  --remote  validate through the API rather than locally
  --help    Show this message and exit.
```
