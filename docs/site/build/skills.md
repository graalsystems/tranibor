---
title: Write a skill
description: Package what an agent should know how to do as a skill, add it to your organisation, and give it to agents.
sidebar_position: 1
---

# Write a skill

Your team writes release notes its own way: one line per change, the ticket in brackets, breaking
changes first. Instead of repeating that in every agent's instructions, write it once as a **skill**:
a folder with a `SKILL.md` that says when to use it, and the files it brings. Any agent that carries
the skill reads it when the task calls for it.

**What you will be able to do:** write a skill, add it to your organisation from a zip or a git
repository, publish its next versions, and give it to an agent; keep a skill for a project or for yourself, and share it.

**Before you start:**

- for the organisation's library, the right to manage it (an organisation administrator). A skill of your own needs no
  right, and an owner of a project writes its skills;
- an agent to give the skill to: see [Build an agent](agents.md).

:::note A skill grants nothing
A skill is knowledge, not permission. It cannot open a tool, a host or a file: `allowed-tools` is
refused. What an agent may call is decided by its version and its project ([Tools](tools.md)).
:::

## 1. Write the folder

```text
release-notes-style/
├── SKILL.md
└── examples/good.md
```

`SKILL.md` starts with YAML front matter: `name` (lower-case letters, digits and `-`, the skill's
slug) and `description` (what an agent reads to decide whether to use it). The rest is plain markdown.

```markdown
---
name: release-notes-style
description: How the billing team writes release notes. Use it whenever you write or review release notes.
---

# Release notes, the billing team's way

- One line per change, in the imperative: "Add credit notes", not "Added".
- The ticket in brackets at the end: `(FIN-42)`.
- Breaking changes first, under a "Breaking" heading, each with what the reader must do.
- No internal names: say what the customer sees.

`examples/good.md` shows a release that follows these rules.
```

Limits: 256 files and 5 MiB at most. Paths must stay inside the folder, symbolic links are refused,
and the only binary files taken are images and fonts (512 KiB each at most).

## 2. Add it to your organisation

**From a zip, in the console:** zip the folder, then in the sidebar **Skills**, card **Import a
skill**, choose the archive. The same by API:

```bash
cd release-notes-style && zip -r ../release-notes-style.zip . && cd ..
curl -s "$TRANIBOR_API_URL/api/v1/orgs/acme/skills/import" -H "Authorization: Bearer $TRANIBOR_TOKEN" \
  -H 'Content-Type: application/zip' --data-binary @release-notes-style.zip
```

**From a git repository:** in **Skills**, card **Import from a repository**, give the repository, the
branch, tag or commit, and the folder, then **Preview**: Tranibor reads the skills it finds, and
**Import** takes them at the exact commit shown. Public repositories on `github.com` and `gitlab.com`
are read; your organisation keeps a list of allowed sources. Tranibor can later tell you that a new
commit changes the skill (**Check for an update**); it never applies an update by itself.

**From the library:** the **Library** tab of **Skills** lists the skills shipped with the platform;
**Install** adds one.

**What you should see:** the skill under **Installed**, version 1, with its gate (below).

## 3. Know the review gate

Every version is rated when it is added:

| Risk | When | What happens |
| --- | --- | --- |
| `low` | a `SKILL.md` alone | usable at once |
| `medium` | references or assets | usable at once |
| `high` | a script, an executable file, an outbound URL, a credential-like string, or an MCP reference | waits until **another** administrator approves it (**Approve v1**); no agent can use it before |

An XML namespace (`xmlns="http://schemas.openxmlformats.org/…"`) or a namespace URI in an XML file
is a name, not an outbound URL: a PowerPoint or Word template in a skill does not make it high risk.
The skill's page shows the findings one line per kind with a count; open a line for the details.

**Read a skill:** its page opens on **Preview**: the name and description from `SKILL.md`, what the
skill holds (for example *PowerPoint template · 33 files under skeleton/ppt*), every file in a folded
tree, and the instructions as they read. **Raw** shows each file exactly as stored; a file picked in
the Preview opens there.

## 4. Publish the next version

A version never changes. Import the folder again (the zip, or a new commit): Tranibor publishes the
next version of the skill whose `name` matches. Agents that name the skill without a version take the
latest one at their next run; an agent that pinned a version keeps it.

**Archive**, on the skill's page, withdraws it from the organisation: Ask no longer offers it, and no new version of an
agent may carry it. Its versions and its name are kept, and **Bring back** offers it again. An agent already published
with it keeps the version it carries: **Carried by** lists them. Only an organisation administrator sees the button.

## 5. Give it to an agent

In the agent's page, section **Skills**, add `release-notes-style`; or in the agent's spec:

```json
{ "skills": [{ "slug": "release-notes-style" }] }
```

Add `"version": 2` to pin one version. At run time the runner lays the skill's files where the
agent's backend reads skills (for Claude Code, `.claude/skills/`) and checks their digest first.

## A skill for a project, or for you

The library is your organisation's. A skill can also belong to a project or to one person. Ask uses it in a discussion
([Start from a gesture or a skill](../use/assistants.md#start-from-a-gesture-or-a-skill)); an agent cannot carry it until it is
shared with the organisation.

| Whose | Who reads it | Who writes it |
| --- | --- | --- |
| **Mine** | you alone: an administrator sees how many personal skills exist, never what they hold | you |
| **A project's** | whoever reads the project. `/` lists it in every discussion; Ask picks it by itself only in one about that project | an owner of the project |
| **Organisation** | every member | an organisation administrator |

**Write one:**

1. In the sidebar, **Skills**, choose **Mine** or **A project's**, then **New skill**.
2. Give its **Name** and **When to use it**. Ask reads that sentence to decide whether the skill fits, so name the
   occasion: "Use it whenever you write or review release notes".
3. Write the **Instructions**, then press **Create the skill**. You can also write the `SKILL.md` file yourself, or upload
   a zip.
4. Press **Try it in Ask**: a new discussion opens with the skill named in the box.

**New version** publishes the next one; versions never change. **Archive** keeps the skill and stops offering it.

The review gate is the same, with one difference: a version rated `high` is **refused** and the page shows what was
found. Nobody reviews it. An administrator may publish such a skill in the library, where a second administrator reads it.

**Share one:** on its page, under **Share**, choose the organisation or a project. If you may write skills there, it is
shared at once. Otherwise your request waits under **Requests to share**, and somebody who may write there accepts it, or
refuses it with a reason. Sharing copies the latest version: yours stays yours, and a later change is shared again.

A personal skill is deleted thirty days after its owner leaves the organisation: nobody reads it meanwhile, and an owner
who comes back finds it. A project's is deleted with the project. A copy already shared stays.

**Decide for your organisation:** an administrator opens **Admin** > **Ask**, card **Skills**. One switch says whether
projects and people have their own skills, the other whether Ask picks a skill by itself. Both are on. Switched off,
what exists is kept and no longer offered.

## What can go wrong

| Message | Why | Fix |
| --- | --- | --- |
| `SKILL.md must start with its YAML front matter` | no `---` block at the top | add the front matter |
| `` `description` is missing `` | an empty or absent description | describe when to use the skill |
| `a skill declares no permission (allowed-tools)` | the front matter has `allowed-tools` | remove it; grant tools on the agent |
| `` SKILL.md is named `x`, the skill `y` `` | a new version whose `name` differs | keep the same `name` |
| `422` with `skill.slug_reserved` | `library` and `catalogue` are reserved names | rename the skill |
| **Not published**, with a list | a version of a project's or a personal skill was rated `high` | remove what the list names, or ask an administrator to publish it in the library |
| `409`, *already exists* | creating a skill whose name is taken | publish its next version instead |
| `409`, `egress_required` (git import) | the repository's host is not open | an administrator allows it in the same step |

## Go further

- [Build an agent](agents.md) that carries the skill.
- [Package skills and agents as a plugin](plugins.md), to share them between organisations.
