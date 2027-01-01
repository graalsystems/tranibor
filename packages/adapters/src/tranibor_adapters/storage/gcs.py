# SPDX-License-Identifier: Apache-2.0
"""The Google Cloud Storage store (S87-17), in the JSON API over `httpx` — no SDK in the core.

GCS speaks S3 only with HMAC keys, which a Workload Identity does not have: this store takes the
bearer token of the pod's Google service account instead (`tokens.GceMetadataToken`, GKE Workload
Identity). The store URL is `gs://<bucket>/<prefix>`; the endpoint defaults to
`https://storage.googleapis.com` (another one for an emulator).
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import suppress
from urllib.parse import quote

import httpx

from .base import (
    CHECK_TIMEOUT,
    PART_SIZE,
    STREAM_PIECE,
    ObjectNotFoundError,
    ObjectStoreError,
    in_parts,
    open_stream,
    send,
)
from .tokens import TokenSource

SCHEME = "gs://"
DEFAULT_ENDPOINT = "https://storage.googleapis.com"


class GcsObjectStore:
    """A bucket of Google Cloud Storage. Without a `token_source` the calls are anonymous (an emulator)."""

    def __init__(
        self,
        url: str,
        *,
        endpoint: str = "",
        token_source: TokenSource | None = None,
        client: httpx.AsyncClient | None = None,
        timeout: float = 60.0,
    ) -> None:
        if not url.startswith(SCHEME):
            raise ValueError(f"a GCS object store URL starts with {SCHEME}, not `{url}`")
        bucket, _, prefix = url.removeprefix(SCHEME).partition("/")
        if not bucket:
            raise ValueError(f"no bucket in `{url}`")
        self.bucket = bucket
        self.prefix = prefix.strip("/")
        self.endpoint = (endpoint or DEFAULT_ENDPOINT).rstrip("/")
        self.token_source = token_source
        self._client = client
        self._timeout = timeout
        #: A resumable upload's chunks are multiples of 256 KiB, but the last.
        self.part_size = PART_SIZE

    def _full_key(self, key: str) -> str:
        key = key.lstrip("/")
        return f"{self.prefix}/{key}" if self.prefix else key

    def url_of(self, key: str) -> str:
        return f"{SCHEME}{self.bucket}/{self._full_key(key)}"

    def _object(self, key: str) -> str:
        """An object's name as one path segment: every `/` encoded, as the JSON API requires."""
        return quote(self._full_key(key), safe="")

    async def _request(
        self,
        method: str,
        path: str,
        *,
        data: bytes = b"",
        headers: dict[str, str] | None = None,
        timeout: float | None = None,
    ) -> httpx.Response:
        sent = dict(headers or {})
        if self.token_source is not None:
            sent["Authorization"] = f"Bearer {await self.token_source.token()}"
        return await send(
            self._client,
            method,
            f"{self.endpoint}{path}",
            what=f"object store ({self.endpoint})",
            timeout=timeout or self._timeout,
            content=data if method == "POST" else None,
            headers=sent,
        )

    def _refused(self, method: str, key: str, response: httpx.Response) -> ObjectStoreError:
        return ObjectStoreError(
            f"object store refused {method} {self.url_of(key)}: {response.status_code} {response.text[:300]}"
        )

    async def put(self, key: str, data: bytes, media_type: str) -> str:
        """A simple media upload: one request, which the JSON API takes up to 5 TiB."""
        name = quote(self._full_key(key), safe="")
        response = await self._request(
            "POST",
            f"/upload/storage/v1/b/{self.bucket}/o?uploadType=media&name={name}",
            data=data,
            headers={"Content-Type": media_type or "application/octet-stream"},
        )
        if response.status_code >= 300:
            raise self._refused("PUT", key, response)
        return self.url_of(key)

    async def _authorised(self) -> dict[str, str]:
        if self.token_source is None:
            return {}
        return {"Authorization": f"Bearer {await self.token_source.token()}"}

    async def _to_session(
        self, method: str, address: str, data: bytes | None, headers: dict[str, str]
    ) -> httpx.Response:
        return await send(
            self._client,
            method,
            address,
            what=f"object store ({self.endpoint})",
            timeout=self._timeout,
            content=data,
            headers={**headers, **await self._authorised()},
        )

    async def put_stream(self, key: str, chunks: AsyncIterator[bytes], media_type: str) -> str:
        """A resumable upload, cancelled when anything fails; one chunk or less is a plain upload."""
        parts = in_parts(chunks, self.part_size)
        held = await anext(parts, b"")
        if len(held) < self.part_size:
            return await self.put(key, held, media_type)
        name = quote(self._full_key(key), safe="")
        begun = await self._request(
            "POST",
            f"/upload/storage/v1/b/{self.bucket}/o?uploadType=resumable&name={name}",
            headers={"X-Upload-Content-Type": media_type or "application/octet-stream"},
        )
        address = begun.headers.get("location", "")
        if begun.status_code >= 300 or not address:
            raise self._refused("PUT", key, begun)
        sent_so_far = 0
        try:
            # One chunk is held back, so that the last one is sent knowing the total.
            while held:
                following = await anext(parts, b"")
                end = sent_so_far + len(held)
                total = str(end) if not following else "*"
                answer = await self._to_session(
                    "PUT",
                    address,
                    held,
                    {"Content-Range": f"bytes {sent_so_far}-{end - 1}/{total}"},
                )
                if answer.status_code not in ((308,) if following else (200, 201)):
                    raise self._refused("PUT", key, answer)
                sent_so_far, held = end, following
        except BaseException:
            with suppress(Exception):
                await self._to_session("DELETE", address, None, {})
            raise
        return self.url_of(key)

    async def get_stream(self, key: str) -> AsyncIterator[bytes]:
        url = f"{self.endpoint}/storage/v1/b/{self.bucket}/o/{self._object(key)}?alt=media"
        what = f"object store ({self.endpoint})"
        async with open_stream(
            self._client, url, what=what, timeout=self._timeout, headers=await self._authorised()
        ) as response:
            if response.status_code == 404:
                raise ObjectNotFoundError(f"no object at {self.url_of(key)}")
            if response.status_code >= 300:
                await response.aread()
                raise self._refused("GET", key, response)
            async for piece in response.aiter_bytes(STREAM_PIECE):
                yield piece

    async def get(self, key: str) -> bytes:
        response = await self._request("GET", f"/storage/v1/b/{self.bucket}/o/{self._object(key)}?alt=media")
        if response.status_code == 404:
            raise ObjectNotFoundError(f"no object at {self.url_of(key)}")
        if response.status_code >= 300:
            raise self._refused("GET", key, response)
        return response.content

    async def delete(self, key: str) -> None:
        """Deletes the object; 404 is taken as done. It needs `storage.objects.delete`."""
        response = await self._request("DELETE", f"/storage/v1/b/{self.bucket}/o/{self._object(key)}")
        if response.status_code >= 300 and response.status_code != 404:
            raise self._refused("DELETE", key, response)

    async def check(self) -> None:
        """Lists at most one object under the prefix: it writes nothing and needs only
        `storage.objects.list`, which `roles/storage.objectUser` grants (reading the bucket's own
        metadata would need `storage.buckets.get`, which it does not)."""
        prefix = f"&prefix={quote(self.prefix + '/', safe='')}" if self.prefix else ""
        response = await self._request(
            "GET", f"/storage/v1/b/{self.bucket}/o?maxResults=1&fields=kind{prefix}", timeout=CHECK_TIMEOUT
        )
        if response.status_code < 300:
            return
        hint = f" ({self.token_source.kind})" if self.token_source is not None else "; no identity is set"
        reasons = {
            401: "the store refused the credentials",
            403: "the store refused the credentials",
            404: f"bucket `{self.bucket}` does not exist",
        }
        reason = reasons.get(response.status_code, f"it answered {response.status_code}")
        raise ObjectStoreError(f"object store {self.endpoint}: {reason}{hint}")


__all__ = ["DEFAULT_ENDPOINT", "GcsObjectStore"]
