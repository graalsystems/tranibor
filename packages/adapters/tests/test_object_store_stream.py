"""S112-45: an object written from an iterator goes by parts, never whole, and a failure leaves nothing;
each store against a scripted transport."""

from __future__ import annotations

from collections.abc import AsyncIterator

import httpx
import pytest
from tranibor_adapters.fakes.storage import FakeObjectStore
from tranibor_adapters.storage import (
    AzureBlobObjectStore,
    GcsObjectStore,
    ObjectNotFoundError,
    ObjectStoreError,
    S3ObjectStore,
)


async def _chunks(*sizes: int, then: Exception | None = None) -> AsyncIterator[bytes]:
    for number, size in enumerate(sizes):
        yield bytes([65 + number]) * size
    if then is not None:
        raise then


class S3:
    """A bucket that takes multipart uploads."""

    def __init__(self, *, refuse_part: str = "", error_on_complete: bool = False) -> None:
        self.objects: dict[str, bytes] = {}
        self.uploads: dict[str, dict[int, bytes]] = {}
        self.calls: list[tuple[str, str]] = []
        self.refuse_part, self.error_on_complete = refuse_part, error_on_complete

    def __call__(self, request: httpx.Request) -> httpx.Response:
        query, key = dict(request.url.params), request.url.path
        self.calls.append((request.method, "&".join(sorted(query))))
        assert "Signature=" in request.headers["authorization"]
        if request.method == "POST" and "uploads" in query:
            self.uploads["up/1+="] = {}
            return httpx.Response(200, text="<R><UploadId>up/1+=</UploadId></R>")
        if request.method == "PUT" and "partNumber" in query:
            if query["partNumber"] == self.refuse_part:
                return httpx.Response(500, text="no")
            self.uploads[query["uploadId"]][int(query["partNumber"])] = request.content
            return httpx.Response(200, headers={"etag": f'"{query["partNumber"]}"'})
        if request.method == "POST":
            if self.error_on_complete:
                return httpx.Response(200, text="<Error><Code>InternalError</Code></Error>")
            parts = self.uploads.pop(query["uploadId"])
            self.objects[key] = b"".join(parts[n] for n in sorted(parts))
            return httpx.Response(200, text="<CompleteMultipartUploadResult/>")
        if request.method == "DELETE":
            self.uploads.pop(query.get("uploadId", ""), None)
            return httpx.Response(204)
        if request.method == "PUT":
            self.objects[key] = request.content
            return httpx.Response(200)
        if key not in self.objects:
            return httpx.Response(404)
        return httpx.Response(200, content=self.objects[key])


def _s3(server: S3) -> S3ObjectStore:
    client = httpx.AsyncClient(transport=httpx.MockTransport(server))
    store = S3ObjectStore("s3://bucket/pre", access_key="k", secret_key="s", client=client)
    store.part_size = 10
    return store


async def _read(store: object, key: str) -> bytes:
    return b"".join([piece async for piece in store.get_stream(key)])  # type: ignore[attr-defined]


async def test_s3_sends_parts_of_one_size_and_completes_them() -> None:
    server = S3()
    store = _s3(server)

    url = await store.put_stream("a.zip", _chunks(4, 4, 4, 11), "application/zip")

    assert url == "s3://bucket/pre/a.zip"
    assert await _read(store, "a.zip") == b"AAAABBBBCCCC" + b"D" * 11
    assert [c for c in server.calls if c[1] == "partNumber&uploadId"] == [("PUT", "partNumber&uploadId")] * 3
    assert server.uploads == {}


async def test_s3_puts_a_small_object_in_one_request() -> None:
    server = S3()

    await _s3(server).put_stream("a.zip", _chunks(3), "application/zip")

    assert server.calls == [("PUT", "")]


@pytest.mark.parametrize(
    ("server", "chunks"),
    [
        (S3(refuse_part="2"), lambda: _chunks(25)),
        (S3(error_on_complete=True), lambda: _chunks(25)),
        (S3(), lambda: _chunks(25, then=RuntimeError("the writer lost its turn"))),
    ],
    ids=["a part refused", "an error in a 200", "the iterator raised"],
)
async def test_s3_aborts_an_upload_that_fails(server: S3, chunks: object) -> None:
    with pytest.raises((ObjectStoreError, RuntimeError)):
        await _s3(server).put_stream("a.zip", chunks(), "application/zip")  # type: ignore[operator]

    assert server.objects == {} and server.uploads == {}
    assert server.calls[-1] == ("DELETE", "uploadId")


async def test_s3_says_a_streamed_object_that_is_not_there() -> None:
    with pytest.raises(ObjectNotFoundError):
        await _read(_s3(S3()), "nothing")


async def test_azure_puts_blocks_then_their_list() -> None:
    blocks: dict[str, bytes] = {}
    blobs: dict[str, bytes] = {}

    def azure(request: httpx.Request) -> httpx.Response:
        query = dict(request.url.params)
        if query.get("comp") == "block":
            blocks[query["blockid"]] = request.content
        elif query.get("comp") == "blocklist":
            names = [part.split("</Latest>")[0] for part in request.content.decode().split("<Latest>")[1:]]
            blobs[request.url.path] = b"".join(blocks[name] for name in names)
        elif request.method == "GET":
            return httpx.Response(200, content=blobs[request.url.path])
        else:
            raise AssertionError(str(request.url))
        return httpx.Response(201)

    store = AzureBlobObjectStore(
        "azblob://box/pre",
        endpoint="https://acme.blob.core.windows.net",
        account_key="c2VjcmV0",  # gitleaks:allow
        client=httpx.AsyncClient(transport=httpx.MockTransport(azure)),
    )
    store.part_size = 10

    await store.put_stream("a.zip", _chunks(25), "application/zip")

    assert await _read(store, "a.zip") == b"A" * 25
    assert sorted(len(block) for block in blocks.values()) == [5, 10, 10]


@pytest.mark.parametrize("fails", [False, True])
async def test_gcs_sends_a_resumable_upload_and_cancels_one_that_fails(fails: bool) -> None:
    ranges: list[str] = []
    body = bytearray()
    cancelled: list[str] = []

    def gcs(request: httpx.Request) -> httpx.Response:
        if request.method == "POST":
            return httpx.Response(200, headers={"location": "https://storage.googleapis.com/session/1"})
        if request.method == "DELETE":
            cancelled.append(request.url.path)
            return httpx.Response(499)
        ranges.append(request.headers["content-range"])
        body.extend(request.content)
        return httpx.Response(200 if not ranges[-1].endswith("*") else 308)

    store = GcsObjectStore("gs://bucket", client=httpx.AsyncClient(transport=httpx.MockTransport(gcs)))
    store.part_size = 10
    broken = RuntimeError("lost") if fails else None

    if fails:
        with pytest.raises(RuntimeError):
            await store.put_stream("a.zip", _chunks(25, then=broken), "application/zip")
        assert cancelled == ["/session/1"]
    else:
        await store.put_stream("a.zip", _chunks(25), "application/zip")
        assert ranges == ["bytes 0-9/*", "bytes 10-19/*", "bytes 20-24/25"]
        assert bytes(body) == b"A" * 25 and cancelled == []


async def test_the_fake_keeps_nothing_of_a_write_that_failed() -> None:
    store = FakeObjectStore()

    with pytest.raises(RuntimeError):
        await store.put_stream("a", _chunks(5, then=RuntimeError("no")), "text/plain")
    await store.put_stream("b", _chunks(2, 2), "text/plain")

    assert list(store.objects) == ["b"]
    assert await _read(store, "b") == b"AABB"
