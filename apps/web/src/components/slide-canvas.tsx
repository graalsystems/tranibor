// SPDX-License-Identifier: Apache-2.0
"use client";

import type { CSSProperties } from "react";
import { useMessages } from "@/lib/i18n";
import type {
  Presentation,
  Slide,
  SlideParagraph,
  SlideShape,
} from "@/lib/office/pptx";

const EMU_PER_POINT = 12700;

/** A font size that follows the slide's width, so a slide reads the same at any size on screen. */
function fontSize(deck: Presentation, points: number): string {
  return `${((points * EMU_PER_POINT) / deck.width) * 100}cqw`;
}

function SlideText({
  deck,
  paragraph,
  noWrap = false,
}: {
  deck: Presentation;
  paragraph: SlideParagraph;
  noWrap?: boolean;
}) {
  const first = paragraph.runs[0];
  return (
    <p
      style={{
        margin: 0,
        lineHeight: paragraph.lineHeight,
        textAlign: paragraph.align,
        paddingLeft: `${paragraph.level * 2.2}cqw`,
        fontSize: first ? fontSize(deck, first.sizePt) : fontSize(deck, 12),
      }}
    >
      {paragraph.bullet && <span aria-hidden>{`${paragraph.bullet} `}</span>}
      {paragraph.runs.map((run, index) => (
        <span
          key={index}
          style={{
            fontSize: fontSize(deck, run.sizePt),
            fontWeight: run.bold ? 700 : undefined,
            fontStyle: run.italic ? "italic" : undefined,
            textDecoration: run.underline ? "underline" : undefined,
            color: run.color,
            fontFamily: run.font ? `"${run.font}", sans-serif` : undefined,
            whiteSpace: noWrap ? "pre" : "pre-wrap",
          }}
        >
          {run.text}
        </span>
      ))}
    </p>
  );
}

const JUSTIFY: Record<
  NonNullable<SlideShape["anchor"]>,
  CSSProperties["justifyContent"]
> = {
  top: "flex-start",
  middle: "center",
  bottom: "flex-end",
};

function Shape({ deck, shape }: { deck: Presentation; shape: SlideShape }) {
  const { t } = useMessages();
  const style: CSSProperties = {
    position: "absolute",
    left: `${(shape.x / deck.width) * 100}%`,
    top: `${(shape.y / deck.height) * 100}%`,
    width: `${(shape.width / deck.width) * 100}%`,
    height: `${(shape.height / deck.height) * 100}%`,
    transform: shape.rotation ? `rotate(${shape.rotation}deg)` : undefined,
    backgroundColor: shape.fill,
    border: shape.line ? `1px solid ${shape.line}` : undefined,
    borderRadius:
      shape.corners === "ellipse"
        ? "50%"
        : shape.corners === "round"
          ? "8%"
          : undefined,
    display: "flex",
    flexDirection: "column",
    justifyContent: JUSTIFY[shape.anchor ?? "top"],
    // PowerPoint does not clip text that overflows its box, and neither does the preview.
    overflow: shape.image || shape.table ? "hidden" : "visible",
    whiteSpace: shape.noWrap ? "nowrap" : undefined,
    padding:
      shape.paragraphs.length > 0 && shape.insets
        ? [1, 2, 3, 0]
            .map((side) => `${(shape.insets![side]! / deck.width) * 100}cqw`)
            .join(" ")
        : undefined,
  };
  if (shape.image) {
    return (
      // eslint-disable-next-line @next/next/no-img-element -- an object URL of raster bytes from the file
      <img
        src={shape.image}
        alt=""
        style={{ ...style, objectFit: "fill", padding: 0 }}
      />
    );
  }
  if (shape.chart) {
    return (
      <div
        style={{
          ...style,
          border: "1px dashed #999",
          alignItems: "center",
          justifyContent: "center",
          color: "#666",
          fontSize: "1.2cqw",
        }}
        data-testid="office-chart"
      >
        {t("partsB.officeView.chart")}
      </div>
    );
  }
  if (shape.table) {
    return (
      <div style={style}>
        <table
          style={{ width: "100%", borderCollapse: "collapse", color: "#000" }}
        >
          <tbody>
            {shape.table.map((row, r) => (
              <tr key={r}>
                {row.map((cell, c) => (
                  <td
                    key={c}
                    style={{
                      border: "1px solid #bbb",
                      padding: "0.3cqw 0.5cqw",
                      verticalAlign: "top",
                      backgroundColor: cell.fill,
                    }}
                  >
                    {cell.paragraphs.map((paragraph, p) => (
                      <SlideText key={p} deck={deck} paragraph={paragraph} />
                    ))}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    );
  }
  return (
    <div style={style}>
      {shape.paragraphs.map((paragraph, index) => (
        <SlideText
          key={index}
          deck={deck}
          paragraph={paragraph}
          noWrap={shape.noWrap}
        />
      ))}
    </div>
  );
}

/**
 * One slide drawn at the deck's aspect ratio, as wide as its container: the stage, a thumbnail, the
 * full-screen show and the audience window all draw it. Its own layout is inline, so that it draws the same
 * in a window that has none of the console's style sheets.
 */
export function SlideCanvas({
  deck,
  slide,
  className,
}: {
  deck: Presentation;
  slide: Slide;
  className?: string;
}) {
  return (
    <div
      className={className}
      style={{
        position: "relative",
        width: "100%",
        overflow: "hidden",
        aspectRatio: `${deck.width} / ${deck.height}`,
        containerType: "inline-size",
        backgroundColor: slide.background ?? "#ffffff",
        backgroundImage: slide.backgroundImage
          ? `url("${slide.backgroundImage}")`
          : undefined,
        backgroundSize: "cover",
        color: "#000000",
      }}
    >
      {slide.shapes.map((shape, at) => (
        <Shape key={at} deck={deck} shape={shape} />
      ))}
    </div>
  );
}
