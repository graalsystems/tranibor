---
title: Knowledge
description: Give agents documents to read, from uploads, Confluence, SharePoint, git, the web or an MCP server, and decide who may use and change them.
sidebar_position: 5
---

# Knowledge

A knowledge base is a set of documents a person curates and agents only read: an architecture
framework, security rules, runbooks, a product's documentation, a few decks and spreadsheets. This page
shows how to create one, feed it, keep it current, and decide who uses it.

**What you will be able to do**

- Create a knowledge base for one project, or for the whole organisation.
- Feed it with uploads and with sources that sync on their own.
- Choose how runs read it: as files, or as a searchable index.
- Decide which runs are served it and who may change it.
- Keep a knowledge base as code, in a file you review.

## Before you start

- For a project's own knowledge base: **Project owner** on that project.
- For an organisation-wide knowledge base, or one shared by several projects: **Organisation admin**.
- To sync from Confluence or SharePoint: a connector of that kind, declared by an organisation admin
  (see [Connectors](connectors.md)).
- To sync from an MCP server's resources (a data platform, a data catalogue): an MCP connector,
  declared by an organisation admin.

An [assistant](assistants.md) reads the knowledge bases its plugin seeded, and cites the documents it
uses.

## Knowledge or memory?

| | Knowledge base | Memory |
| :-- | :-- | :-- |
| Holds | Documents a person chose | What agents learnt from work |
| Written by | People: uploads and synced sources | Runs propose, people accept |
| Agents | Read only | Read, and propose |

For a handful of facts only one work item needs, give the document as an input of the work item
instead of keeping a base that must be synced.

## Small corpus or large corpus?

A knowledge base can hold its documents itself (**built in**) or be a window on an **external index** that
another system fills. Choose by the size of the corpus and by who must see what.

| | Built in | External index |
| :-- | :-- | :-- |
| Corpus size | Up to 5 000 documents per base (`TRANIBOR_KNOWLEDGE_MAX_DOCUMENTS`); a few hundred is comfortable | Tens of thousands of documents and more |
| Who cleans the data | The platform converts what you upload or sync | A document pipeline you run extracts, cleans and loads the index |
| Who sees which document | **Per base**: everyone who may read the base reads all its documents | **Per document**: the index decides, from the person's e-mail, groups and linked accounts |
| Freshness | As of the last sync of each source | As of the last load of the index, permissions included |
| What the platform holds | The documents, their text and their index | Only a pointer to the index; it never writes to it |
| Upload, sources, sync, distillation, eval set | Yes | No |

The limits are plain. The built-in search is exact, not approximate, which is right up to its ceiling and no
further; **per-document permissions exist only for an external index**, so do not index a broad site in one
built-in base if some of its pages are for fewer people. A third way needs no index at all: an assistant with
a `documents` plugin searches Confluence or SharePoint live, with the person's own rights, one question at a
time.

A built-in base also has a **search language** (words as written by default; French, English, German, Spanish,
Italian, Dutch or Portuguese), chosen when you create it and changeable on its page: the search then also finds
other forms of a word in that language, and changing it re-indexes the base in the background. An external base
has none, because its index decides.

## Create a knowledge base

### For one project

1. Open the project, then **Knowledge** in the sidebar. It lists the project's own bases, then those
   shared with every project.
2. Press **New knowledge base**, give it a name, and create it. It is served to this project's runs
   only, and the project's owners curate it.

### For the organisation

1. Open **Knowledge** in the organisation's sidebar. It lists every base, with who uses each one.
2. In **Create a knowledge base**, choose who it is for: the whole organisation, a list of projects, or
   the people of some identity-provider groups (a group's base is for people, never for a run).

### On an external index

1. An organisation admin declares the index once, as a connector of kind **Knowledge indexes**
   (see [Connecting an external knowledge index](../../deployment.md#connecting-an-external-knowledge-index)).
2. In **Create a knowledge base**, answer **Where is the index?** with **External index**. Choose the
   connector, give the **project** in the index, and, if you want to show only part of it, its **sources**
   and **containers**. If the index uses a principal that every member holds (for example `org:all`), write
   it in **Everyone principal**; leave it empty otherwise.
3. Create it. The page shows where the base points and what the index holds. Search it there: each citation
   links to its page at the source.

An external base has no documents of its own, so it has no upload, no source to sync and no distillation.
**The index decides, document by document, what each person sees**; the base's scope and grants only decide
who may open the base. A project's own **New knowledge base** page asks the same question, but offers **External index** only to an
organisation admin, because the connector's key may read as any person. A project owner who is not one creates
built-in bases there, and asks an admin for an external one (or for the organisation's **Knowledge** page).

If the index does not answer, a search says which base did not and that its result is incomplete; the other
bases still answer.

## Feed it

Open the base. Its status banner says whether it can be used now: **Ready**, or still converting or
syncing, with a progress bar.

- **Upload documents**: Word, PowerPoint, Excel, PDF, HTML, Markdown, text, YAML, JSON, TOML, up to
  20 MiB each by default. Each file is converted to text in the background; uploading a file with the
  same name replaces it.
- **Add a source** that syncs on a schedule: a **Confluence space or page tree**, **SharePoint /
  OneDrive**, a **git repository**, a **web site** or an **MCP server's resources**. For a web source, tick **This page only (no links
  followed)** for one address, and **Include linked documents (PDF, Word, PowerPoint, Excel)** to read
  the files it links to.

An **MCP server's resources** source reads what the server publishes as MCP resources: a data
platform's table descriptions, a catalogue's glossary, a product's reference pages. Narrow it with a
**URI prefix** and **media types**. A resource the server stops listing leaves the base at the next
sync.

Another Tranibor instance is one such server: its MCP door publishes its documentation as resources
(see [MCP](../integrate/mcp.md)). Declare an MCP connector to `https://<instance>/mcp` with a token of
scope `mcp:read`, then a source with the prefix of the pages you want, such as
`https://<docs site>/use/`.

Each source shows when it last synced, what it added, updated, deleted or skipped, and its last error.
A document deleted at the source leaves the base at the next sync.

What conversion keeps: headings, slide titles and speaker notes, tables, each sheet of a workbook as a
table with the values Excel last saved. What it loses: **images and charts are not described**. A scanned
PDF page is read by OCR only in a base that has it turned on; elsewhere a scanned PDF fails, and a scanned page
inside another PDF is named in the document's warnings.

**Turning OCR on.** In the **Documents** tab, the **Reading scanned pages (OCR)** card turns OCR on for the base,
chooses the model, and caps the pages read per document and the spend per month. **Estimate** says how many pages
the base would read, and what it would cost, before anything is spent; saving converts again the documents that
have pages to read. The platform's own model, `local/tesseract`, sends nothing anywhere and costs nothing. A
gateway model enabled for OCR in **Models** reads harder pages, but it is paid and receives each page as an
image, so only an administrator chooses it, and only if the base's data class admits it. A document's viewer says
which pages were read by OCR and by which model, and **Read again** reads them with another model for that
document alone. Text read by OCR may hold misread words: every passage taken from it says so where it is cited.

## Choose how runs read it

On the base's page, the **How runs read it** card sets the **Serving mode**:

| Mode | How it works | Use it when |
| :-- | :-- | :-- |
| Files | The ready documents are laid read-only in the run's workspace; the agent reads them like any file | The text fits in a model's context: up to roughly 200,000 tokens |
| Index | The documents are cut into passages; the agent searches them and cites what it used | The base is larger, or you want citations |

To check an index, write a few questions with the documents expected to answer them (the **Eval set**)
and run it.

## Let an agent read it

A base is read by the agents that name it, in runs of the projects it is served to. The base's
**Who uses it** card lists the **Agents that read it** and the **Runs it may be served to**. To add one,
name the base in the agent's knowledge (see [Agents](../build/agents.md)). A run whose project is not
served a base its agent names does not start, and says why.

## Decide who may change it

Reach decides which runs are served a base. **Grants** decide which people may change it. On the
base's **Access** card, give a member, a group or a project's members a role:

| Gesture | Viewer | Editor | Owner | Organisation admin, or owner of the owning project |
| :-- | :-- | :-- | :-- | :-- |
| Read | yes | yes | yes | yes |
| Upload, add a source, sync, distil, rename | no | yes | yes | yes |
| Share, archive | no | no | yes | yes |
| Widen who it is served to, restrict it | no | no | no | yes |

A **restricted** base is read by people only through a grant, and served to a run only on behalf of
the person who started the work item. A work item started by a schedule or a tracker names no person,
so its runs stop before they start. What such a run writes stays visible only to the base's readers.

A sync from Confluence, SharePoint or an MCP server reads with the connector's own account: everything
that account can read in the chosen space (or under the chosen prefix) becomes readable by the base's
readers. Give that account access to what you mean
to share, and nothing else.

## Turn a base into a skill

A base can be **distilled** into a skill of short principles, each citing the document it came from.
The page first shows an estimate (documents, model calls, cost) with no model call; you can leave the
biggest documents out. The distilled skill waits for an administrator's review before any agent
carries it.

## Keep a knowledge base as code

A manifest describes a base, its sources, its uploads and its eval set. Applying it makes the base
match the file; applying it again changes nothing.

```yaml
apiVersion: tranibor/v1
kind: KnowledgeBase
slug: billing-docs
name: Billing documentation
description: The product's documentation and the finance team's rules, for the billing agents.
scope: projects
projects: [billing-api]
serving_mode: index
sources:
  - name: handbook
    kind: git
    config:
      url: https://github.com/acme/handbook.git
      ref: main
      paths: ["docs/**/*.md"]
    interval_minutes: 60
  - name: public-pricing
    kind: web
    config:
      url: https://acme.example/pricing
      max_depth: 1
    interval_minutes: 1440
uploads:
  - finance/*.xlsx
eval:
  - question: How is a credit note numbered?
    expected: [numbering.md]
```

```bash
tranibor knowledge apply -f billing-docs.yaml --dry-run
tranibor knowledge apply -f billing-docs.yaml
tranibor knowledge sync billing-docs
tranibor knowledge eval billing-docs
```

`--dry-run` prints the plan and changes nothing. Without `--prune`, sources and uploads the file does
not list are left alone. These commands need an organisation admin's token.

## What can go wrong

| Symptom | What to do |
| :-- | :-- |
| A document reads **Failed** | Read its reason: a file too large, a format the converter does not read. Fix the file and upload it again. A scanned PDF fails only while OCR is off: turn it on for the base (**Documents** tab) |
| A source cannot be added: the host is not allowed | The organisation must open that host for its network. An admin presses **Allow and continue**; anyone else presses **Ask an administrator** |
| A Confluence or SharePoint source cannot sync | The organisation has no connector of that kind yet; ask an organisation admin |
| An MCP source fails with "answers people only" | The connector has no credential of its own; a sync acts for nobody. Ask an admin to give it one |
| An external base's page shows a red banner instead of its counts | The index did not answer as it should: the banner gives its reason (the connector is missing, the key was refused, the index is down). An admin fixes the connector; nothing is lost, the base only points at the index |
| A search says a result is incomplete | The index of the named base did not answer, so its passages are missing: it does not prove the knowledge is silent. Try again, or tell an admin |
| A run stops before it starts and names a knowledge base | The run's project is not served that base, or the base is restricted and the work item names no person who reads it |

## Go further

- [Knowledge bases](../../usage.md#knowledge-bases), in depth: conversion, sources, distillation.
- [Skills](../build/skills.md): what a distilled base becomes.
