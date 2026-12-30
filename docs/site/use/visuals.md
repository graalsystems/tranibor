---
title: Carousels and reels
description: Let a workflow turn what an agent wrote into a carousel (PDF and pictures) or a short video, checked before anybody approves it.
sidebar_position: 12
---

# Carousels and reels

A workflow can draw a **carousel** or a **reel** from what an agent wrote. The agent writes the words. A step
without any model draws them, in your colours, always the same way.

- A carousel is a PDF, which LinkedIn shows page by page, and one JPEG picture per page. Each is 1080 × 1350.
- A reel is a vertical video, MP4, 1080 × 1920, from 3 to 90 seconds. It has no sound: add music in the app.

**What you will be able to do**

- Tell an agent how to write a carousel or a reel.
- Draw it in your colours, with your logo.
- Send it back to the agent when a text is too long.

## Before you start

- You may change the project's workflow.
- The administrator of the installation has mapped the job image `render-check`
  ([deployment](../../deployment.md)). The workflow editor refuses the image's name otherwise.

## What the agent writes

The agent writes one JSON object. Put the example that suits you in the instructions of your agent, and say what
the carousel is about. All the texts are plain: no Markdown, no HTML, no picture.

A carousel has 2 to 20 pages. This one shows every kind of page:

```json
{
  "title": "Bread in numbers",
  "language": "en",
  "pages": [
    { "kind": "cover", "title": "One oven, one year", "text": "What a small bakery really makes." },
    { "kind": "point", "label": "1", "title": "Twelve thousand loaves", "text": "Six days a week, all year.", "note": "Counted at the till, not at the oven." },
    { "kind": "list", "title": "What it takes", "items": ["Four tonnes of flour", "Two bakers", "A very early start"] },
    { "kind": "choice", "label": "You want", "title": "Bread for tomorrow morning", "answer": "Order before six", "text": "We bake to order at night." },
    { "kind": "highlight", "title": "When should you come?", "text": "At seven, when it is warm.", "note": "At nine there is more choice." },
    { "kind": "closing", "title": "Come by", "text": "We open at seven.", "lines": ["bakery.example"] }
  ]
}
```

A reel has scenes. A scene lasts what `seconds` says, from 1 to 15, or the time it takes to read it:

```json
{
  "title": "How we check a loaf",
  "language": "en",
  "scenes": [
    { "kind": "statement", "title": "The oven says it is ready.", "seconds": 2.5 },
    { "kind": "statement", "title": "Who checked?", "accented": true },
    { "kind": "list", "title": "A baker looks.", "items": ["The crust is brown", "It sounds hollow", "It is still raw inside"], "wrong": "It is still raw inside", "result": "Back in the oven." },
    { "kind": "decision", "title": "And you choose.", "text": "This one?", "choices": ["Another", "This one"], "chosen": "This one" },
    { "kind": "closing", "title": "The bakery", "text": "Open at seven.", "link": "bakery.example" }
  ]
}
```

`text`, `label`, `note`, `lines`, `result`, `wrong`, `link` and `accented` may be left out. A list holds 1 to 8 texts.

## Add the steps to the workflow

Two steps run the command `tranibor-visuals`. The first checks that every text fits; when one does not, its reason
goes back to the agent. The second draws the files that a person then approves.

```yaml
apiVersion: tranibor/v1
kind: Workflow
metadata:
  name: carousel
  version: 1
  description: "An agent writes a carousel, a step without a model draws it, a person approves it."
actors:
  writer: { type: agent, role: write, agent: writer, model: "profile:standard" }
  checker:
    type: job
    role: check
    image: render-check
    command: [tranibor-visuals, carousel, --from, pages, --problem, problem]
  artist:
    type: job
    role: draw
    image: render-check
    command: [tranibor-visuals, carousel, --from, pages, --to, carousel, --brand, '{"name": "The bakery", "accent": "#FFB053"}']
  platform: { type: system }
  editors: { type: human, group: maintainers, sla_hours: 24 }
states:
  idea: { display: Idea, kind: wait }
  written: { display: Written }
  checked: { display: Checked }
  fits: { display: Ready to draw }
  drawn: { display: To approve, kind: wait }
  approved: { display: Approved, terminal: true }
  needs_human: { display: Needs a human, kind: wait }
transitions:
  - id: t-write
    from: idea
    to: written
    by: writer
    inputs: [pages, problem, human_feedback]
    outputs: [pages]
    output_types: { pages: json }
    on_fail: { to: idea, max_attempts: 2, escalate_to: needs_human }
  - id: t-check
    from: written
    to: checked
    by: checker
    inputs: [pages]
    optional_outputs: [problem]
    on_fail: { to: written, max_attempts: 2, escalate_to: needs_human }
  - { id: t-rewrite, from: checked, to: idea, by: platform, when: { problem: { not_in: [""] } } }
  - { id: t-fits, from: checked, to: fits, by: platform }
  - id: t-draw
    from: fits
    to: drawn
    by: artist
    inputs: [pages]
    outputs: [carousel]
    output_types: { carousel: pdf }
    on_fail: { to: fits, max_attempts: 2, escalate_to: needs_human }
  - { id: t-approve, from: drawn, to: approved, by: editors, on_reject: idea }
  - { id: t-resume, from: needs_human, to: idea, by: editors }
```

The pictures come with the PDF, under the names `carousel_1.jpg`, `carousel_2.jpg` and so on. For a step that needs
some of them, such as a post on Instagram, declare them too: `outputs: [carousel, carousel_1, carousel_2]`, with the
type `jpeg`. The step then fails when the carousel has fewer pages.

For a reel, write `reel` instead of `carousel` after `tranibor-visuals`, and give the output the type `mp4`.

## Your colours and your logo

`--brand` is a JSON object. Every key may be left out.

| Key | What it colours |
| --- | --- |
| `name` | nothing: the name written at the foot of each page, when there is no logo |
| `background`, `ink`, `muted` | the page, its text, and its secondary text |
| `accent`, `line` | the numbers, notes and answers; the lines between two rows |
| `cover`, `cover_ink` | the first page and the highlighted ones: one colour, or a list of two or three for a gradient; and their text |

Colours are written `#RRGGBB`. Two colours nobody could read together are refused.

`--logo` is the source of an SVG file, of at most 4,096 characters. It is drawn in one shade on the first and last pages.

## What can go wrong

- **A text does not fit.** It is first drawn smaller. When that is not enough, the reason names the page and the text to
  shorten.
- **A character is missing.** The font covers the Latin alphabet. Other alphabets are drawn only if the image has a
  font for them, and emoji are not.
- **The step fails on its image.** The image `render-check` is older than the release that brought `tranibor-visuals`.
  Ask your administrator to map the image of the release you run.

## Go further

- [Workflows](workflows.md)
- [The workflow file, key by key](../reference/workflow-yaml.md)
- [Approve and refuse](decisions.md)
