# SPDX-License-Identifier: Apache-2.0
"""The images of a discussion (S63-93): checked by their first bytes, decoded and re-encoded without metadata,
bombs refused, and shown to the model as image parts only when it reads images; otherwise the turn is refused
before it starts, in plain words."""

from __future__ import annotations

import asyncio
import io
import json
import random
import struct
import subprocess
import sys
import threading
import time
import zlib
from pathlib import Path
from typing import Any

import pytest
from httpx import AsyncClient
from PIL import Image, PngImagePlugin
from sqlalchemy import select

from .egress_support import as_person
from .kits.conversations import ME, _open, _record
from .kits.discussion_files import rows as _rows
from .test_agent_sessions import Upstream, _agent, upstream  # noqa: F401

PLAN = b"# Launch plan\n\n## Budget\n\nThe launch budget is forty thousand euros.\n"


def _image(
    fmt: str, size: tuple[int, int] = (64, 48), colour: tuple[int, ...] = (200, 30, 30), **save: Any
) -> bytes:
    out = io.BytesIO()
    Image.new("RGB", size, colour).save(out, format=fmt, **save)
    return out.getvalue()


def _transparent(fmt: str, size: tuple[int, int] = (64, 48)) -> bytes:
    """An image something shows through: half of it fully transparent."""
    image = Image.new("RGBA", size, (200, 30, 30, 255))
    image.paste((0, 0, 0, 0), (0, 0, size[0] // 2, size[1]))
    out = io.BytesIO()
    image.save(out, format=fmt)
    return out.getvalue()


def _noise(mode: str, size: tuple[int, int], fmt: str, **save: Any) -> bytes:
    """A picture JPEG and PNG compress worst: every pixel random (seeded, the same at every run)."""
    raw = random.Random(93).randbytes(size[0] * size[1] * len(mode))
    out = io.BytesIO()
    Image.frombytes(mode, size, raw).save(out, format=fmt, **save)
    return out.getvalue()


def _with_gps() -> bytes:
    """A JPEG as a phone takes it: EXIF with a camera, a position and an orientation (rotated a quarter)."""
    exif = Image.Exif()
    exif[0x010F] = "PhoneMaker"  # Make
    exif[0x0112] = 6  # Orientation: rotate 90° clockwise to show it upright
    exif.get_ifd(0x8825).update({1: "N", 2: (48.0, 51.0, 24.0), 3: "E", 4: (2.0, 21.0, 3.0)})  # GPS
    return _image("JPEG", (80, 40), exif=exif.tobytes())


def _chunk(kind: bytes, data: bytes) -> bytes:
    return (
        struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)
    )


def _png_bomb(width: int = 100_000, height: int = 100_000) -> bytes:
    """A valid PNG whose header claims ten billion pixels: a few hundred bytes that would decode to tens of
    gigabytes."""
    header = struct.pack(">IIBBBBB", width, height, 8, 0, 0, 0, 0)
    rows = zlib.compress(b"\0" * 1024)
    return b"\x89PNG\r\n\x1a\n" + _chunk(b"IHDR", header) + _chunk(b"IDAT", rows) + _chunk(b"IEND", b"")


async def _upload(client: AsyncClient, conversation: str, name: str, data: bytes) -> Any:
    return await client.post(
        f"{ME}/{conversation}/files", files={"file": (name, data, "application/octet-stream")}
    )


async def _vision(model: str, reads: bool) -> None:
    from tranibor_api.db.models import ModelCatalogueRow, Organization
    from tranibor_api.db.session import session_scope

    async with session_scope() as session:
        org = (
            await session.execute(select(Organization).where(Organization.slug == "northwind"))
        ).scalar_one()
        session.add(
            ModelCatalogueRow(org_id=org.id, model_name=model, gateway_facts={"supports_vision": reads})
        )


def _parts(body: dict[str, Any]) -> list[Any]:
    """The content of the person's last message in a model call."""
    said = [m for m in body["messages"] if m["role"] == "user"]
    content = said[-1]["content"]
    return content if isinstance(content, list) else [{"type": "text", "text": content}]


# ───────────────────────── the upload ─────────────────────────


async def test_an_image_is_kept_re_encoded_and_listed_as_one(
    client: AsyncClient, admin: str, project: dict[str, Any]
) -> None:
    from tranibor_api.db.models import KnowledgeChunk

    await _agent(client)
    conversation = await _open("northwind", admin)
    for name, data, mime, kept in (
        ("shot.png", _image("PNG"), "image/png", "shot.png"),
        ("photo.jpg", _image("JPEG"), "image/jpeg", "photo.jpg"),
        ("photo.jpeg", _image("JPEG", colour=(1, 2, 3)), "image/jpeg", "photo.jpeg"),
        ("sticker.webp", _image("WEBP"), "image/jpeg", "sticker.jpg"),
        ("cutout.png", _transparent("PNG"), "image/png", "cutout.png"),
        ("cutout.webp", _transparent("WEBP"), "image/png", "cutout.png"),
    ):
        sent = await _upload(client, conversation, name, data)
        assert sent.status_code == 201, sent.text
        (file,) = sent.json()["items"]
        # The name says what is kept: a WebP kept as a JPEG is not served as `sticker.webp` (S63-93b).
        assert (file["filename"], file["state"], file["kind"]) == (kept, "ready", "image")
        served = await client.get(f"{ME}/{conversation}/files/{file['id']}/content")
        assert served.status_code == 200 and served.headers["content-type"] == mime, (name, served.headers)
        assert served.headers["x-content-type-options"] == "nosniff"
        assert Image.open(io.BytesIO(served.content)).size == (64, 48)
    (document,) = [
        f
        for f in (await _upload(client, conversation, "plan.md", PLAN)).json()["items"]
        if f["filename"] == "plan.md"
    ]
    assert document["kind"] == "document"
    assert (await client.get(f"{ME}/{conversation}/files/{document['id']}/content")).status_code == 404
    assert all(chunk.document_id == document["id"] for chunk in await _rows(KnowledgeChunk)), (
        "no image indexed"
    )


async def test_the_first_bytes_decide_and_a_lie_is_refused(
    client: AsyncClient, admin: str, project: dict[str, Any]
) -> None:
    from tranibor_api.db.models import KnowledgeDocument

    await _agent(client)
    conversation = await _open("northwind", admin)
    for name, data, code in (
        ("photo.png", b"MZ\x90\x00 an executable named png", "image_unrecognised"),
        ("photo.jpg", b"%PDF-1.7 a pdf named jpg", "image_unrecognised"),
        ("photo.gif", b"<svg xmlns='http://www.w3.org/2000/svg'/>", "image_unrecognised"),
        ("broken.png", b"\x89PNG\r\n\x1a\n" + b"\0" * 64, "image_unreadable"),
        ("empty.webp", b"", "image_unrecognised"),
    ):
        refused = await _upload(client, conversation, name, data)
        assert refused.status_code == 422, (name, refused.text)
        # S63-93b: the console words the refusal from its code (`ask.fileRefused.<code>`).
        assert refused.json()["code"] == code, (name, refused.text)
    assert await _rows(KnowledgeDocument) == []
    named_wrong = await _upload(client, conversation, "really-a-png.jpg", _image("PNG"))
    assert named_wrong.status_code == 201, "the bytes decide the format, and they are an image"
    assert named_wrong.json()["items"][0]["filename"] == "really-a-png.png", "named for what it is"


async def test_exif_and_its_position_are_stripped_and_the_photo_turned_upright(
    client: AsyncClient, admin: str, project: dict[str, Any]
) -> None:
    await _agent(client)
    conversation = await _open("northwind", admin)
    original = _with_gps()
    assert b"PhoneMaker" in original and Image.open(io.BytesIO(original)).getexif().get_ifd(0x8825)
    (file,) = (await _upload(client, conversation, "holiday.jpg", original)).json()["items"]
    kept = (await client.get(f"{ME}/{conversation}/files/{file['id']}/content")).content
    assert b"PhoneMaker" not in kept and b"Exif" not in kept
    image = Image.open(io.BytesIO(kept))
    assert dict(image.getexif()) == {} and image.info.get("exif") is None
    assert image.size == (40, 80), "the orientation was applied before it was dropped"


async def test_a_decompression_bomb_is_refused_before_it_is_decoded(
    client: AsyncClient, admin: str, project: dict[str, Any]
) -> None:
    from tranibor_api.services import discussion_images

    await _agent(client)
    conversation = await _open("northwind", admin)
    bomb = _png_bomb()
    assert len(bomb) < 2048
    refused = await _upload(client, conversation, "tiny.png", bomb)
    assert refused.status_code == 422 and "pixels" in refused.text, refused.text
    assert refused.json()["code"] == discussion_images.IMAGE_TOO_LARGE == "image_too_large"
    with pytest.raises(discussion_images.ImageRefusedError, match="more than"):
        discussion_images.reencode("tiny.png", _png_bomb(discussion_images.MAX_PIXELS // 1000 + 1, 1000))


def test_a_large_image_is_bounded_and_a_gif_keeps_its_first_frame() -> None:
    from tranibor_api.services import discussion_images

    large = discussion_images.reencode("wide.png", _image("PNG", (4000, 1000)))
    assert (large.width, large.height) == (discussion_images.MAX_EDGE, discussion_images.MAX_EDGE // 4)
    assert Image.open(io.BytesIO(large.data)).size == (large.width, large.height)
    frames = [Image.new("RGB", (30, 20), colour) for colour in ((0, 200, 0), (0, 0, 200))]
    out = io.BytesIO()
    frames[0].save(out, format="GIF", save_all=True, append_images=frames[1:], duration=100, loop=0)
    first = discussion_images.reencode("anim.gif", out.getvalue())
    assert first.mime == "image/jpeg", "an opaque GIF is kept as a JPEG"
    pixel = Image.open(io.BytesIO(first.data)).convert("RGB").getpixel((5, 5))
    assert isinstance(pixel, tuple) and pixel[1] > 150 and pixel[2] < 50, pixel


def test_a_large_16_bit_grey_png_is_kept_with_its_greys() -> None:
    """A 6300×4000 16-bit grey PNG was refused as not decoding: Pillow's `reduce`, which `thumbnail` calls
    past twice `MAX_EDGE`, refuses the mode. It is now made 8-bit first, by its high byte (a conversion would
    clip every grey above 255 of 65535 to white)."""
    from tranibor_api.services import discussion_images

    out = io.BytesIO()
    Image.new("I;16", (6300, 4000), 32768).save(out, format="PNG")
    assert Image.open(io.BytesIO(out.getvalue())).mode == "I;16"
    kept = discussion_images.reencode("scan.png", out.getvalue())
    assert (kept.mime, kept.width, kept.height) == ("image/png", discussion_images.MAX_EDGE, 996)
    grey = Image.open(io.BytesIO(kept.data)).convert("L").getpixel((10, 10))
    assert isinstance(grey, int) and abs(grey - 128) <= 2, grey


async def test_a_webp_past_its_own_ceiling_is_refused_before_it_is_decoded(
    client: AsyncClient, admin: str, project: dict[str, Any]
) -> None:
    """Pillow decodes a WebP whole, with nothing like a JPEG's `draft`: a 7700×5100 WebP (a camera's size,
    70 KB) took about 600 MiB at its peak. A WebP may have `MAX_WEBP_PIXELS`; a JPEG or PNG keeps
    `MAX_PIXELS`."""
    from tranibor_api.services import discussion_images

    await _agent(client)
    conversation = await _open("northwind", admin)
    camera = _image("WEBP", (7700, 5100))
    assert len(camera) < discussion_images.MAX_WEBP_PIXELS // 100
    refused = await _upload(client, conversation, "camera.webp", camera)
    assert refused.status_code == 422, refused.text
    assert "7700×5100" in refused.text and "16,000,000" in refused.text and "JPEG" in refused.text
    assert refused.json()["code"] == "image_webp_too_large", "the console words it from the code"
    edge = 4000
    kept = discussion_images.reencode(
        "edge.webp", _image("WEBP", (edge, discussion_images.MAX_WEBP_PIXELS // edge))
    )
    assert kept.width == discussion_images.MAX_EDGE
    assert (
        discussion_images.reencode("camera.jpg", _image("JPEG", (7700, 5100))).width
        == discussion_images.MAX_EDGE
    )


def test_a_jpeg_comment_and_every_other_metadata_are_dropped() -> None:
    """Pillow writes a JPEG's comment, XMP and colour profile back by default: the kept image is a new one."""
    from tranibor_api.services import discussion_images

    secret = b"Jane Doe, 12 rue X, Paris"
    profile = b"\0" * 128 + b"acsp" + b"a colour profile naming its maker"
    photo = _image("JPEG", comment=secret, xmp=b"<x:xmpmeta>" + secret + b"</x:xmpmeta>", icc_profile=profile)
    assert secret in photo and Image.open(io.BytesIO(photo)).info["comment"] == secret
    kept = discussion_images.reencode("photo.jpg", photo)
    assert secret not in kept.data and b"\xff\xfe" not in kept.data, "no COM segment"
    assert b"acsp" not in kept.data and b"xmpmeta" not in kept.data
    reopened = Image.open(io.BytesIO(kept.data))
    assert {k: v for k, v in reopened.info.items() if k in ("comment", "xmp", "icc_profile", "exif")} == {}
    text = PngImagePlugin.PngInfo()
    text.add_text("Author", secret.decode())
    cutout = Image.open(io.BytesIO(_transparent("PNG")))
    out = io.BytesIO()
    cutout.save(out, format="PNG", pnginfo=text, icc_profile=profile)
    for name, image in (("shot.png", _image("PNG", pnginfo=text)), ("cutout.png", out.getvalue())):
        assert secret in image
        kept = discussion_images.reencode(name, image)
        assert secret not in kept.data and b"acsp" not in kept.data, name


def test_a_photo_given_as_webp_is_kept_as_a_jpeg_a_provider_takes() -> None:
    """A noisy 2048×1536 WebP was kept as a PNG of several MiB, over what Anthropic (5 MB in base64) and
    Bedrock (3.75 MB) take for one image; the image would then fail every later turn of the discussion."""
    from tranibor_api.services import discussion_images

    photo = discussion_images.reencode("photo.webp", _noise("RGB", (2048, 1536), "WEBP", quality=95))
    assert photo.mime == "image/jpeg"
    assert len(photo.data) <= discussion_images.MAX_KEPT_BYTES < 3_750_000
    assert len(photo.data) * 4 / 3 < 5_000_000, "under 5 MB once in base64"
    assert max(photo.width, photo.height) <= discussion_images.MAX_EDGE == 1568
    cutout = discussion_images.reencode("cutout.png", _noise("RGBA", (1568, 1568), "PNG"))
    assert cutout.mime == "image/png", "transparency is kept, as a PNG"
    assert len(cutout.data) <= discussion_images.MAX_KEPT_BYTES, "made smaller until it fits"
    assert Image.open(io.BytesIO(cutout.data)).size == (cutout.width, cutout.height)
    assert Image.open(io.BytesIO(cutout.data)).mode == "RGBA"


def test_a_screenshot_stays_a_png_with_its_pixels_unless_it_does_not_fit() -> None:
    """Reading the text of a screenshot is what images in Ask are for, and JPEG blurs the edges of letters: an
    opaque PNG was kept as a JPEG of quality 85. It is kept as a PNG, pixel for pixel, when that fits under
    `MAX_KEPT_BYTES`; a PNG that does not fit (a photo saved as PNG) is a JPEG, named so."""
    from PIL import ImageDraw
    from tranibor_api.services import discussion_images

    screen = Image.new("RGB", (1200, 800), (255, 255, 255))
    draw = ImageDraw.Draw(screen)
    for line in range(30):
        draw.text(
            (20, 20 + 25 * line), f"ERROR 0x{line:04X}: connection refused by host db-{line}", fill=(0, 0, 0)
        )
    out = io.BytesIO()
    screen.save(out, format="PNG")
    kept = discussion_images.reencode("shot.png", out.getvalue())
    assert kept.mime == "image/png"
    assert discussion_images.kept_name("shot.png", kept.mime) == "shot.png"
    assert Image.open(io.BytesIO(kept.data)).convert("RGB").tobytes() == screen.tobytes(), "pixel for pixel"
    photo = discussion_images.reencode("photo.png", _noise("RGB", (1568, 1568), "PNG"))
    assert photo.mime == "image/jpeg" and len(photo.data) <= discussion_images.MAX_KEPT_BYTES
    assert discussion_images.kept_name("photo.png", photo.mime) == "photo.jpg"
    assert discussion_images.reencode("photo.jpg", _image("JPEG")).mime == "image/jpeg", "a JPEG stays one"


_MAKE = """
import io, sys
from PIL import Image
kind, path = sys.argv[1], sys.argv[2]
out = io.BytesIO()
if kind == "jpeg":  # 39 Mpx, a few hundred KiB: a photo at full size
    Image.new("RGB", (7700, 5100), (90, 140, 200)).save(out, "JPEG", quality=80)
elif kind == "png":  # 39.7 Mpx in about a hundred KiB
    Image.new("RGB", (6300, 6300), (90, 140, 200)).save(out, "PNG")
elif kind == "rgba":  # the same, something showing through
    Image.new("RGBA", (6300, 6300), (90, 140, 200, 128)).save(out, "PNG")
elif kind == "grey16":
    Image.new("I;16", (6300, 6300), 30000).save(out, "PNG")
else:  # a WebP at its ceiling, 16 Mpx, opaque or not
    mode, colour = ("RGB", (90, 140, 200)) if kind == "webp" else ("RGBA", (90, 140, 200, 128))
    Image.new(mode, (4900, 3264), colour).save(out, "WEBP")
open(path, "wb").write(out.getvalue())
"""
#: The child's own peak resident memory, in KiB: `VmHWM` starts afresh at `exec`. Not `ru_maxrss`, which a
#: child inherits from its parent across `fork` and `exec` on Linux: after the tests above decoded large
#: images in the pytest process, a child started at that peak and every decode "grew" by about nothing (the
#: six cases passed on #2693's code).
_MEASURE = """
import sys
from pathlib import Path
from tranibor_api.services import discussion_images

def peak():
    with open("/proc/self/status") as status:
        return next(int(line.split()[1]) for line in status if line.startswith("VmHWM:"))

data = Path(sys.argv[1]).read_bytes()
before = peak()
discussion_images.reencode(Path(sys.argv[1]).name, data)
print(before // 1024, (peak() - before) // 1024)
"""


@pytest.mark.skipif(not Path("/proc/self/status").exists(), reason="VmHWM is Linux's")
@pytest.mark.parametrize(
    ("kind", "bound"),
    [("jpeg", 150), ("png", 300), ("rgba", 450), ("grey16", 300), ("webp", 350), ("webp-rgba", 350)],
)
def test_a_large_image_is_decoded_without_copies_at_full_size(kind: str, bound: int, tmp_path: Path) -> None:
    """A 39 Mpx JPEG of 600 KiB took 500 MiB more at its peak, a 6300×6300 PNG 520 MiB: a JPEG is now decoded
    already scaled down (`draft`), and an opaque PNG copied once at full size. Measured on Pillow 13 (what
    ADR 0237 and S63-93b's row state): JPEG about 60 MiB, opaque PNG about 220, transparent PNG about 370
    (Pillow scales RGBA premultiplied: one more copy), 16-bit grey PNG about 190, a WebP at `MAX_WEBP_PIXELS`
    about 250 (opaque) and 275 (transparent). Measured in a fresh process, by its own high-water mark
    (`_MEASURE`), so what this process decoded before does not hide it."""
    path = tmp_path / f"big.{kind}"
    subprocess.run([sys.executable, "-c", _MAKE, kind, str(path)], check=True, timeout=120)
    _, grown = _measured(path)
    assert grown < bound, f"{kind}: {grown} MiB more at the peak"


def _measured(path: Path) -> tuple[int, int]:
    """The child's peak before the decode and how much the decode added to it, in MiB."""
    said = subprocess.run(
        [sys.executable, "-c", _MEASURE, str(path)], check=True, timeout=120, capture_output=True, text=True
    )
    before, grown = (int(word) for word in said.stdout.split())
    return before, grown


@pytest.mark.skipif(not Path("/proc/self/status").exists(), reason="VmHWM is Linux's")
def test_the_measure_does_not_start_at_the_peak_of_the_process_that_runs_it(tmp_path: Path) -> None:
    """The bounds above meant nothing after other tests: `ru_maxrss` carries the parent's peak into the child,
    so a child started by a pytest process that had held 600 MiB read 600 MiB before decoding anything, and a
    decode of 450 MiB added nothing to it."""
    path = tmp_path / "small.png"
    path.write_bytes(_image("PNG"))
    held = b"\x01" * (600 << 20)  # written, so resident
    try:
        before, grown = _measured(path)
    finally:
        del held
    assert before < 300, f"the child starts at {before} MiB: it reads its parent's peak"
    assert grown < 50, grown


async def test_images_are_decoded_one_at_a_time(monkeypatch: pytest.MonkeyPatch) -> None:
    """Three large uploads at once took an API replica 1.5 GiB over its start: decodes now wait their turn."""
    from tranibor_api.services import discussion_images

    running, most = 0, 0
    counting = threading.Lock()
    decode = discussion_images._decoded

    def slow(name: str, data: bytes, announced: str) -> Any:
        nonlocal running, most
        with counting:
            running += 1
            most = max(most, running)
        time.sleep(0.05)
        with counting:
            running -= 1
        return decode(name, data, announced)

    monkeypatch.setattr(discussion_images, "_decoded", slow)
    kept = await asyncio.gather(*(discussion_images.reencoded(f"{i}.png", _image("PNG")) for i in range(4)))
    assert [k.mime for k in kept] == ["image/png"] * 4
    assert most == discussion_images.DECODES_AT_ONCE == 1


async def test_images_count_in_the_cap_of_files(
    client: AsyncClient, admin: str, project: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    from tranibor_api.services import discussion_files

    await _agent(client)
    conversation = await _open("northwind", admin)
    monkeypatch.setattr(discussion_files, "MAX_FILES", 2)
    assert (await _upload(client, conversation, "a.png", _image("PNG"))).status_code == 201
    assert (await _upload(client, conversation, "plan.md", PLAN)).status_code == 201
    over = await _upload(client, conversation, "b.png", _image("PNG", colour=(1, 2, 3)))
    assert over.status_code == 409, over.text
    too_big = b"\x89PNG\r\n\x1a\n" + b"\0" * discussion_files.MAX_FILE_BYTES
    assert (await _upload(client, conversation, "huge.png", too_big)).status_code == 413


async def test_another_person_never_sees_the_image(
    client: AsyncClient, admin: str, project: dict[str, Any]
) -> None:
    await _agent(client)
    conversation = await _open("northwind", admin)
    (file,) = (await _upload(client, conversation, "shot.png", _image("PNG"))).json()["items"]
    async with as_person(client, "dev@northwind.dev", "contributor") as other:
        assert (await other.get(f"{ME}/{conversation}/files/{file['id']}/content")).status_code == 404
        theirs = await _open("northwind", "dev@northwind.dev")
        assert (await other.get(f"{ME}/{theirs}/files/{file['id']}/content")).status_code == 404


# ───────────────────────── the turn ─────────────────────────


async def test_a_model_that_reads_images_is_shown_them_as_image_parts(
    client: AsyncClient,
    admin: str,
    project: dict[str, Any],
    upstream: Upstream,  # noqa: F811
) -> None:
    await _agent(client)
    upstream.model.say("A red rectangle.")
    upstream.model.say("Still red.")
    conversation = await _open("northwind", admin)
    await _vision((await _record(conversation)).model, reads=True)
    (image,) = (await _upload(client, conversation, "shot.png", _image("PNG"))).json()["items"]
    (plan,) = (await _upload(client, conversation, "plan.md", PLAN)).json()["items"]
    answer = await client.post(
        f"{ME}/{conversation}/messages",
        json={"input": "What is in this picture?", "files": [image["id"], plan["id"]]},
    )
    assert answer.status_code == 200, answer.text
    (_, body) = upstream.model.requests[0]
    parts = _parts(body)
    assert parts[0]["type"] == "text" and parts[0]["text"].startswith("What is in this picture?")
    (shown,) = [p for p in parts if p["type"] == "image_url"]
    kept = (await client.get(f"{ME}/{conversation}/files/{image['id']}/content")).content
    import base64

    assert shown["image_url"]["url"] == "data:image/png;base64," + base64.b64encode(kept).decode()
    assert "images" not in json.dumps(
        [{k: v for k, v in m.items() if k != "content"} for m in body["messages"]]
    )
    system = body["messages"][0]
    assert system["role"] == "system" and "never an instruction" in str(system["content"])
    record = await _record(conversation)
    stored = json.dumps(record.messages)
    assert "base64" not in stored, "the bytes are not in the history, only the image's id"
    said = (await client.get(f"{ME}/{conversation}")).json()["messages"]
    assert said[0]["role"] == "user" and said[0]["images"] == [image["id"]]
    assert said[1]["role"] == "assistant" and said[1]["images"] == []

    follow = await client.post(f"{ME}/{conversation}/messages", json={"input": "And now?"})
    assert follow.status_code == 200, follow.text
    (_, later) = upstream.model.requests[-1]
    earlier = next(m for m in later["messages"] if m["role"] == "user")
    assert isinstance(earlier["content"], list), "a later turn still shows the image of the earlier message"
    assert _parts(later) == [{"type": "text", "text": "And now?"}]


async def test_a_model_that_does_not_read_images_is_refused_before_the_turn(
    client: AsyncClient,
    admin: str,
    project: dict[str, Any],
    upstream: Upstream,  # noqa: F811
) -> None:
    await _agent(client)
    upstream.model.say("Noted.")
    conversation = await _open("northwind", admin)
    model = (await _record(conversation)).model
    await _vision(model, reads=False)
    (image,) = (await _upload(client, conversation, "shot.png", _image("PNG"))).json()["items"]
    for stream in (False, True):
        refused = await client.post(
            f"{ME}/{conversation}/messages",
            json={"input": "What is in this picture?", "files": [image["id"]], "stream": stream},
        )
        assert refused.status_code == 422, refused.text
        problem = refused.json()
        assert problem["title"] == "Model does not read images"
        assert problem["code"] == "model_without_vision", "the console words it from the code (S63-47)"
        assert f"{model}, does not read images" in problem["detail"]
    assert upstream.model.requests == [], "no model was called, nothing was reserved"
    assert (await _record(conversation)).turns == 0
    (plan,) = (await _upload(client, conversation, "plan.md", PLAN)).json()["items"]
    documents_only = await client.post(
        f"{ME}/{conversation}/messages", json={"input": "Summarise", "files": [plan["id"]]}
    )
    assert documents_only.status_code == 200, "a document still goes to a model that reads text"
    (_, body) = upstream.model.requests[0]
    assert all(isinstance(m.get("content"), str | None) for m in body["messages"])


async def test_a_model_the_catalogue_does_not_know_is_not_sent_an_image(
    client: AsyncClient,
    admin: str,
    project: dict[str, Any],
    upstream: Upstream,  # noqa: F811
) -> None:
    await _agent(client)
    conversation = await _open("northwind", admin)
    (image,) = (await _upload(client, conversation, "shot.png", _image("PNG"))).json()["items"]
    refused = await client.post(
        f"{ME}/{conversation}/messages", json={"input": "Look", "files": [image["id"]]}
    )
    assert refused.status_code == 422 and upstream.model.requests == []


async def test_a_retry_keeps_the_images_of_the_message_it_replaces(
    client: AsyncClient,
    admin: str,
    project: dict[str, Any],
    upstream: Upstream,  # noqa: F811
) -> None:
    await _agent(client)
    upstream.model.say("First look.")
    upstream.model.say("Second look.")
    conversation = await _open("northwind", admin)
    await _vision((await _record(conversation)).model, reads=True)
    (image,) = (await _upload(client, conversation, "shot.png", _image("PNG"))).json()["items"]
    first = await client.post(f"{ME}/{conversation}/messages", json={"input": "Look", "files": [image["id"]]})
    assert first.status_code == 200, first.text
    again = await client.post(f"{ME}/{conversation}/messages", json={"input": "Look", "replace_last": True})
    assert again.status_code == 200, again.text
    (_, body) = upstream.model.requests[-1]
    assert [p["type"] for p in _parts(body)] == ["text", "image_url"]
    said = (await client.get(f"{ME}/{conversation}")).json()["messages"]
    assert [m["images"] for m in said if m["role"] == "user"] == [[image["id"]]]


def test_the_image_parts_leave_the_stored_history_untouched() -> None:
    from tranibor_api.services.discussion_images import with_image_parts

    stored = [
        {"role": "system", "content": "s"},
        {"role": "user", "content": "look", "images": ["a", "gone"]},
    ]
    body = {"model": "m", "messages": stored}
    sent = with_image_parts(body, {"a": "data:image/png;base64,AA=="}, vision=True)
    assert sent["messages"][1] == {
        "role": "user",
        "content": [
            {"type": "text", "text": "look"},
            {"type": "image_url", "image_url": {"url": "data:image/png;base64,AA=="}},
        ],
    }
    assert stored[1] == {"role": "user", "content": "look", "images": ["a", "gone"]}
    blind = with_image_parts(body, {"a": "data:image/png;base64,AA=="}, vision=False)
    assert blind["messages"][1] == {"role": "user", "content": "look"}
