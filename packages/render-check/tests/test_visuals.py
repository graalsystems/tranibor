# SPDX-License-Identifier: Apache-2.0
"""What `tranibor-visuals` reads and refuses before it opens a browser (ADR 0399)."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any, Final

import pytest
from tranibor_render_check import visuals, visuals_cli
from tranibor_render_check.visuals import ContentError, brand_of, carousel_of, frames, reel_of

ROOT: Final = Path(__file__).parents[3]
GUIDE: Final = ROOT / "docs/site/use/visuals.md"

COVER: Final = {"kind": "cover", "title": "Bread in numbers"}
CLOSING: Final = {"kind": "closing", "title": "Come by", "lines": ["bakery.example"]}


def carousel(*pages: Any, **more: Any) -> str:
    return json.dumps({"title": "Bread", "pages": [COVER, *pages, CLOSING], **more})


def reel(*scenes: Any) -> str:
    return json.dumps({"title": "Bread", "scenes": list(scenes)})


def test_a_content_is_read_as_json_in_a_fence_or_as_a_text() -> None:
    raw = carousel()
    for written in (raw, f"```json\n{raw}\n```\n", json.dumps(raw)):
        assert [page["kind"] for page in carousel_of(written).parts] == ["cover", "closing"]


@pytest.mark.parametrize(
    ("page", "says"),
    [
        ({"kind": "poster", "title": "x"}, "page 2: `kind` is one of cover, point"),
        ({"title": "x"}, "page 2: `kind` is one of"),
        ("a text", "page 2: `kind` is one of"),
        ({"kind": "point"}, "page 2: a `point` needs `title`"),
        ({"kind": "point", "title": "x", "html": "<b>"}, "page 2: a `point` takes no `html`"),
        ({"kind": "list", "title": "x", "items": []}, "page 2: `items` is a list of 1 to 8"),
        ({"kind": "list", "title": "x", "items": [{"a": 1}]}, "page 2, `items`: each is a text"),
        ({"kind": "point", "title": "x" * 401}, "page 2: `title` is a text of 1 to 400"),
        ({"kind": "point", "title": "x", "seconds": 3}, "takes no `seconds`"),
    ],
)
def test_a_page_that_cannot_be_drawn_is_refused_with_its_number_and_the_reason(page: Any, says: str) -> None:
    with pytest.raises(ContentError, match=re.escape(says)):
        carousel_of(carousel(page))


@pytest.mark.parametrize(
    ("raw", "says"),
    [
        ("Here is your carousel!", "the content is not JSON"),
        ("[1]", "the content is a JSON object"),
        (json.dumps({"pages": [COVER, CLOSING]}), "`title` is missing"),
        (json.dumps({"title": "x", "pages": [COVER]}), "`pages` is a list of 2 to 20"),
        (carousel(theme="dark"), "`theme` is not a key"),
        (carousel(language='en"><script>'), "`language` is a code"),
    ],
)
def test_a_content_that_is_no_carousel_is_refused(raw: str, says: str) -> None:
    with pytest.raises(ContentError, match=re.escape(says)):
        carousel_of(raw)


def test_a_text_is_never_markup() -> None:
    page = {"kind": "point", "title": "<script>alert(1)</script>", "text": '<img src="https://a.example/x">'}
    document = visuals.carousel_html(carousel_of(carousel(page)), brand_of('{"name": "<i>Bakery</i>"}'), "")
    assert "<script" not in document and "<img" not in document and "<i>" not in document
    assert "&lt;script&gt;" in document


def test_a_french_question_mark_never_starts_a_line() -> None:
    page = {"kind": "point", "title": "Combien ?"}
    french = visuals.carousel_html(carousel_of(carousel(page, language="fr")), brand_of(None), "")
    assert "Combien\u00a0?" in french
    assert "Combien ?" in visuals.carousel_html(carousel_of(carousel(page)), brand_of(None), "")


def test_the_brand_colours_the_pages_and_its_logo_is_an_image() -> None:
    svg = '<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>'
    brand = brand_of('{"name": "Bakery", "accent": "#FFAA00", "cover": ["#FFB053", "#FF5FC0"]}', svg)
    assert "--accent:#FFAA00;" in brand.css() and "linear-gradient(135deg, #FFB053, #FF5FC0)" in brand.css()
    assert brand.mark().startswith('<img class="logo" alt="Bakery" src="data:image/svg+xml;base64,')
    assert "script" not in brand.mark(), "an SVG shown as an image runs nothing"


@pytest.mark.parametrize(
    ("raw", "logo", "says"),
    [
        ("blue", None, "--brand is not JSON"),
        ('{"font": "Comic"}', None, "whose keys are among"),
        ('{"accent": "red;} body{display:none"}', None, "`accent` is a colour written `#RRGGBB`"),
        ('{"cover": []}', None, "`cover` is one colour"),
        ('{"ink": "#333333"}', None, "`ink` on `background` has a contrast of"),
        ('{"cover": ["#8DB8FF", "#101010"]}', None, "`cover_ink` on `cover` has a contrast of"),
        (None, "logo.png", "--logo is the source of an SVG"),
    ],
)
def test_a_brand_nobody_could_read_is_refused(raw: str | None, logo: str | None, says: str) -> None:
    with pytest.raises(ContentError, match=re.escape(says)):
        brand_of(raw, logo)


def test_a_reels_list_comes_row_by_row_and_lasts_what_it_says() -> None:
    scene = {
        "kind": "list",
        "title": "x",
        "items": ["a", "b"],
        "wrong": "b",
        "result": "Refused",
        "seconds": 5,
    }
    (read,) = reel_of(reel(scene)).parts
    shown = frames(read, "en")
    assert sum(lasts for _, lasts in shown) == pytest.approx(5)
    assert [body.count(" later") for body, _ in shown] == [3, 2, 1, 0]
    assert 'class="wrong' in shown[-1][0]


def test_a_decision_is_pressed_at_the_end() -> None:
    scene = {"kind": "decision", "title": "x", "choices": ["Send back", "Approve"], "chosen": "Approve"}
    (read,) = reel_of(reel(scene)).parts
    assert ["pressed" in body for body, _ in frames(read, "en")] == [False, True]


@pytest.mark.parametrize(
    ("scenes", "says"),
    [
        ([{"kind": "statement", "title": "x", "seconds": 2}], "the reel lasts 2 seconds: from 3 to 90"),
        ([{"kind": "statement", "title": "x", "seconds": 15}] * 7, "the reel lasts 105 seconds"),
        ([{"kind": "statement", "title": "x", "seconds": 0}], "scene 1: `seconds` is a number from 1 to 15"),
        ([{"kind": "statement", "title": "x", "seconds": True}], "scene 1: `seconds` is a number"),
        (
            [{"kind": "decision", "title": "x", "choices": ["a", "b"], "chosen": "c"}],
            "`chosen` is one of them",
        ),
        ([{"kind": "list", "title": "x", "items": ["a"], "wrong": "b"}], "`wrong` is one of the `items`"),
        ([{"kind": "statement", "title": "x", "accented": "yes"}], "`accented` is true or false"),
    ],
)
def test_a_reel_that_cannot_be_drawn_is_refused(scenes: list[Any], says: str) -> None:
    with pytest.raises(ContentError, match=re.escape(says)):
        reel_of(reel(*scenes))


def test_the_step_fails_and_says_why_when_it_can_draw_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.chdir(tmp_path)
    (tmp_path / ".tranibor/inputs").mkdir(parents=True)
    arguments = ["carousel", "--from", "pages", "--to", "deck"]
    assert visuals_cli.main(arguments) == 1
    assert "the step has no input `pages`" in capsys.readouterr().err
    (tmp_path / ".tranibor/inputs/pages.json").write_text("{}", encoding="utf-8")
    assert visuals_cli.main(arguments) == 1
    assert "`title` is missing" in capsys.readouterr().err
    with pytest.raises(SystemExit):
        visuals_cli.main([*arguments[:-1], "../deck"])
    assert not (tmp_path / ".tranibor/job.json").exists()


def test_the_check_gives_the_reason_as_an_output_and_fails_only_on_the_workflows_own_mistake(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.chdir(tmp_path)
    (tmp_path / ".tranibor/inputs").mkdir(parents=True)
    arguments = ["carousel", "--from", "pages", "--problem", "why"]
    assert visuals_cli.main(arguments) == 1, "an input the transition does not declare"
    (tmp_path / ".tranibor/inputs/pages.json").write_text("{}", encoding="utf-8")
    assert visuals_cli.main([*arguments, "--brand", "blue"]) == 1
    assert visuals_cli.main(arguments) == 0
    job = json.loads((tmp_path / ".tranibor/job.json").read_text(encoding="utf-8"))
    assert job["outputs"] == {"why": "`title` is missing: the name of the document"}
    assert not (tmp_path / ".tranibor/outputs").exists()


def test_the_guides_contents_are_contents_the_program_draws() -> None:
    """What the guide tells an author to give their agent is what the program takes."""
    text = GUIDE.read_text(encoding="utf-8")
    blocks = [json.loads(block) for block in re.findall(r"```json\n(.*?)```", text, re.S)]
    pages = next(block for block in blocks if "pages" in block)
    scenes = next(block for block in blocks if "scenes" in block)
    assert {page["kind"] for page in carousel_of(json.dumps(pages)).parts} == set(visuals.PAGES)
    assert {scene["kind"] for scene in reel_of(json.dumps(scenes)).parts} == set(visuals.SCENES)
