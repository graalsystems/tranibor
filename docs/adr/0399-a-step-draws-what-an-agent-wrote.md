# 0399 — A step draws what an agent wrote

- **Status**: accepted, 2026-12-29, by the product owner (story S100-25)
- **Concerns**: `packages/render-check` (`tranibor_render_check/visuals.py`, `visuals_cli.py`, its `Dockerfile`),
  `docs/site/use/visuals.md`; applies [ADR 0056](0056-a-deterministic-step.md) (a deterministic step); completes
  ADR 0397 (story S100-22), which sends the files

## Context

A workflow that prepares a post needs the pictures too: a carousel is a PDF on LinkedIn and pictures on Instagram, a
reel is a vertical video. An agent that draws them with its own code gives another layout each time, needs a browser
and a network for its fonts, and nobody knows before looking whether a text is cut. Everything needed to draw is
already in one image of the release, `render-check`: a headless Chromium, the fonts, and a user without rights.

## Decision

1. **The agent writes the words, a `job` step draws them.** `tranibor-visuals carousel|reel` reads a JSON object from
   the step's input and writes `<output>.pdf` with one JPEG per page (1080 × 1350), or `<output>.mp4` (1080 × 1920,
   H.264). No model, no network, no credential.
2. **A closed set of layouts**, six for a page and four for a scene, each with the texts it takes. All of them are
   plain text: a content brings no HTML, no style, no address and no picture, so nothing in it can fetch or run.
3. **The brand is the workflow's, not the content's**: colours and an SVG logo, arguments of the command, so a person
   who may change the workflow decides them. Two colours under a contrast of 3:1 are refused.
4. **A text that does not fit is seen by the program.** It is drawn smaller, down to 76 %, then refused with its page.
   `--problem` does that check alone and gives the reason as an output, which the workflow hands back to the agent:
   an agent sent back by a failed step does not read why it failed.
5. **In the `render-check` image**, with FFmpeg added to it. An installation that opens pages before delivery has
   nothing to map.

## Alternatives rejected

- **An image of its own.** A second Chromium to publish, sign, scan and pull on every node, for one stylesheet.
- **A plugin in the agents repository.** A plugin's code half needs a job image too, built from the release's runner.
- **HTML written by the agent.** It is the freest, and the page must then be judged like any page a model wrote.
- **A drawing service (Canva, Figma).** An account and a contract per installation, and words that leave before
  anybody approved them.
- **Generated pictures.** A model draws text badly, and a claim in a picture cannot be checked.

## Consequences

- The image grows by FFmpeg and its codecs. H.264 is written by x264, under the GPL, as a separate program.
- A new layout is a change of this repository. That is the price of pages that always hold.
- The fonts cover Latin. Another alphabet falls back on the image's own fonts, or is not drawn.
- A reel has a silent sound track: both networks take it, and music is added in the app.
