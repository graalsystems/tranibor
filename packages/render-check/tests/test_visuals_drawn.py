# SPDX-License-Identifier: Apache-2.0
"""`tranibor-visuals` in a real headless Chromium, as a job step runs it (ADR 0399). `browser`: skipped where
Playwright's Chromium is not installed, and the reel where FFmpeg is not."""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from ._checker import LIBS
from .test_real_browser import pytestmark as browser_only

pytestmark = browser_only

COVER = {"kind": "cover", "title": "Bread in numbers", "text": "What one oven makes in a year."}
CLOSING = {"kind": "closing", "title": "Come by", "lines": ["bakery.example"]}


def _draw(
    kind: str, content: dict[str, Any], at: Path, result: str = "--to"
) -> subprocess.CompletedProcess[str]:
    inputs = at / ".tranibor/inputs"
    inputs.mkdir(parents=True)
    (inputs / "content.json").write_text(json.dumps(content), encoding="utf-8")
    command = [sys.executable, "-m", "tranibor_render_check.visuals_cli", kind, "--from", "content"]
    return subprocess.run(
        [*command, result, "made", "--libs", str(LIBS)],
        cwd=at,
        capture_output=True,
        text=True,
        timeout=180,
        check=False,
    )


def test_a_carousel_is_a_pdf_and_a_picture_per_page_at_the_networks_sizes(tmp_path: Path) -> None:
    from PIL import Image

    page = {
        "kind": "point",
        "label": 1,
        "title": "Twelve thousand loaves",
        "text": "One oven, six days a week.",
    }
    done = _draw("carousel", {"title": "Bread", "pages": [COVER, page, CLOSING]}, tmp_path)
    assert done.returncode == 0, done.stderr
    outputs = tmp_path / ".tranibor/outputs"
    assert sorted(p.name for p in outputs.iterdir()) == ["made.pdf", "made_1.jpg", "made_2.jpg", "made_3.jpg"]
    pdf = (outputs / "made.pdf").read_bytes()
    assert pdf.startswith(b"%PDF-") and pdf.count(b"/Type /Page\n") == 3
    for number in (1, 2, 3):
        with Image.open(outputs / f"made_{number}.jpg") as picture:
            assert (picture.format, picture.size) == ("JPEG", (1080, 1350))
            assert len(set(picture.convert("L").resize((60, 75)).getdata())) > 3, "something is drawn"
    job = json.loads((tmp_path / ".tranibor/job.json").read_text(encoding="utf-8"))
    assert job["facts"]["pages"] == 3 and job["checks"][0]["outcome"] == "passed"


def test_a_long_text_is_drawn_smaller_and_one_too_long_fails_the_step(tmp_path: Path) -> None:
    rows = {
        "kind": "list",
        "title": "The year",
        "items": ["Loaves, cakes and what they cost to bake. " * 3] * 5,
    }
    done = _draw("carousel", {"title": "Bread", "pages": [COVER, rows]}, tmp_path / "smaller")
    assert done.returncode == 0, done.stderr
    rows["items"] = ["Loaves, cakes and what they cost to bake. " * 6] * 8
    done = _draw("carousel", {"title": "Bread", "pages": [COVER, rows]}, tmp_path / "too-long")
    assert done.returncode == 1
    assert "page 2: " in done.stderr and "does not fit" in done.stderr
    assert not (tmp_path / "too-long/.tranibor/job.json").exists()
    checked = _draw("carousel", {"title": "Bread", "pages": [COVER, rows]}, tmp_path / "checked", "--problem")
    assert checked.returncode == 0, checked.stderr
    job = json.loads((tmp_path / "checked/.tranibor/job.json").read_text(encoding="utf-8"))
    assert job["outputs"]["made"].startswith("page 2: ")


@pytest.mark.parametrize("kind", ["carousel", "reel"])
def test_the_check_of_a_content_that_fits_writes_no_file_and_no_problem(kind: str, tmp_path: Path) -> None:
    scenes = [{"kind": "statement", "title": "It is done.", "seconds": 3}]
    content = {
        "title": "Bread",
        **({"pages": [COVER, CLOSING]} if kind == "carousel" else {"scenes": scenes}),
    }
    done = _draw(kind, content, tmp_path, "--problem")
    assert done.returncode == 0, done.stderr
    job = json.loads((tmp_path / ".tranibor/job.json").read_text(encoding="utf-8"))
    assert "outputs" not in job and "bytes" not in job["facts"]
    assert not (tmp_path / ".tranibor/outputs").exists()


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="FFmpeg is not installed here")
def test_a_reel_is_an_h264_video_with_a_sound_track_that_lasts_what_its_scenes_say(tmp_path: Path) -> None:
    scenes = [
        {"kind": "statement", "title": "It is done.", "seconds": 1},
        {"kind": "list", "title": "Checked", "items": ["The tests ran", "The scope holds"], "seconds": 2},
        {"kind": "closing", "title": "Bakery", "seconds": 1},
    ]
    done = _draw("reel", {"title": "Bread", "scenes": scenes}, tmp_path)
    assert done.returncode == 0, done.stderr
    video = tmp_path / ".tranibor/outputs/made.mp4"
    read = subprocess.run(
        ["ffprobe", "-v", "error", "-show_streams", "-of", "json", str(video)],
        capture_output=True,
        text=True,
        check=True,
    )
    picture, sound = sorted(json.loads(read.stdout)["streams"], key=lambda s: s["codec_type"], reverse=True)
    assert (picture["codec_name"], picture["width"], picture["height"]) == ("h264", 1080, 1920)
    assert picture["pix_fmt"] == "yuv420p" and float(picture["duration"]) == pytest.approx(4, abs=0.1)
    assert sound["codec_name"] == "aac"
