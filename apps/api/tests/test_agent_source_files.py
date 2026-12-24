"""One file of a hosted zip version's source, as text (S90-24): what the agent's Contents tab opens.

The zip is the one the version names, read for whoever may read the agent; a path is one of the zip's files
or nothing; a binary file or one over 1 MiB comes back named, with no text."""

from __future__ import annotations

import io
import zipfile
from collections.abc import Iterator

import pytest
from httpx import AsyncClient
from tranibor_adapters.fakes.storage import FakeObjectStore

from .agent_scopes_kit import ADMIN, add_member, as_user

ORG = "/api/v1/orgs/northwind"
MAIN = "from pkg.tools import answer\n\n\ndef main():\n    print(answer('hello'))\n"
TOOLS = "def answer(text):\n    return text.upper()\n"
#: A PNG's header: a NUL byte, never text.
BINARY = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR"
BIG = "x = 1\n" * (1024 * 1024 // 6 + 1)


def _zip(files: dict[str, bytes | str]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, content in files.items():
            archive.writestr(name, content)
    return buffer.getvalue()


SOURCE = _zip(
    {
        "main.py": MAIN,
        "pkg/tools.py": TOOLS,
        "pkg/logo.png": BINARY,
        "pkg/big.py": BIG,
        "latin1.txt": "caf\xe9".encode("latin-1"),
        "requirements.txt": "httpx==0.28.1\n",
    }
)


@pytest.fixture
def store() -> Iterator[FakeObjectStore]:
    from tranibor_api.object_store import use_object_store

    fake = FakeObjectStore()
    use_object_store(fake)
    yield fake
    use_object_store(None)


async def _hosted_agent(client: AsyncClient, slug: str = "triager", scope: str = "org") -> str:
    uploaded = await client.post(
        f"{ORG}/hosted-sources", content=SOURCE, headers={"content-type": "application/zip"}
    )
    assert uploaded.status_code == 201, uploaded.text
    sha256 = str(uploaded.json()["sha256"])
    source = {"type": "zip", "sha256": sha256, "runtime": "python_3_13", "entry_point": ["python", "main.py"]}
    spec = {"instructions": "Triage.", "runtime": {"kind": "hosted", "source": source}}
    created = await client.post(
        f"{ORG}/agents", json={"slug": slug, "display_name": slug, "scope": scope, "spec": spec}
    )
    assert created.status_code == 201, created.text
    return sha256


def _file(slug: str, path: str, version: int = 1) -> str:
    """The path goes as written: an encoded one (`%2e%2e`) reaches the route decoded."""
    return f"{ORG}/agents/{slug}/versions/{version}/source?path={path}"


async def test_a_file_of_the_zip_is_read_as_its_raw_text(
    client: AsyncClient, admin: str, store: FakeObjectStore
) -> None:
    await _hosted_agent(client)

    main = await client.get(_file("triager", "main.py"))
    nested = await client.get(_file("triager", "pkg/tools.py"))

    assert main.status_code == 200, main.text
    assert main.json() == {"path": "main.py", "size_bytes": len(MAIN), "text": MAIN, "unreadable": None}
    assert nested.json()["text"] == TOOLS, "a file in a folder is reached by its path"


async def test_a_binary_or_oversize_file_is_named_and_never_sent(
    client: AsyncClient, admin: str, store: FakeObjectStore
) -> None:
    await _hosted_agent(client)

    png = (await client.get(_file("triager", "pkg/logo.png"))).json()
    latin1 = (await client.get(_file("triager", "latin1.txt"))).json()
    big = (await client.get(_file("triager", "pkg/big.py"))).json()

    assert png == {"path": "pkg/logo.png", "size_bytes": len(BINARY), "text": None, "unreadable": "binary"}
    assert latin1["unreadable"] == "binary" and latin1["text"] is None, "not UTF-8: no garbage"
    assert big == {"path": "pkg/big.py", "size_bytes": len(BIG), "text": None, "unreadable": "too_large"}


@pytest.mark.parametrize(
    "path",
    [
        "../main.py",
        "./main.py",
        "pkg/../main.py",
        "/main.py",
        "%2e%2e/main.py",
        "..%2fmain.py",
        "pkg",
        "pkg/",
        "nope.py",
    ],
)
async def test_a_path_that_is_not_one_of_the_zip_s_files_is_a_404(
    client: AsyncClient, admin: str, store: FakeObjectStore, path: str
) -> None:
    await _hosted_agent(client)

    response = await client.get(_file("triager", path))

    assert response.status_code == 404, (path, response.text)
    assert "text" not in response.json()


@pytest.mark.parametrize("path", ["../main.py", "/main.py", "pkg/../main.py", "./main.py", "pkg", "a\\b"])
async def test_the_reader_refuses_any_path_the_archive_check_would_not_have_named(
    store: FakeObjectStore, path: str
) -> None:
    from tranibor_api.services.hosted_sources import FileNotInSource, read_source_file, store_source

    archive = await store_source(store, "org-1", SOURCE)

    with pytest.raises(FileNotInSource):
        await read_source_file(store, "org-1", archive.sha256, path)
    read = await read_source_file(store, "org-1", archive.sha256, "pkg/tools.py")
    assert read.text == TOOLS


async def test_only_the_zip_the_version_names_is_read(
    client: AsyncClient, admin: str, store: FakeObjectStore
) -> None:
    sha256 = await _hosted_agent(client)
    prompt = await client.post(
        f"{ORG}/agents", json={"slug": "writer", "display_name": "Writer", "spec": {"instructions": "Write."}}
    )
    assert prompt.status_code == 201, prompt.text

    not_hosted = await client.get(_file("writer", "main.py"))
    no_version = await client.get(_file("triager", "main.py", version=9))
    store.objects.clear()
    gone = await client.get(_file("triager", "main.py"))

    assert not_hosted.status_code == 404 and "Source of agent version" in not_hosted.text
    assert no_version.status_code == 404
    assert gone.status_code == 404 and sha256 in gone.text, "an unknown digest is a 404, never a 500"


async def test_the_source_is_read_with_the_agent_s_own_visibility(
    client: AsyncClient, admin: str, store: FakeObjectStore
) -> None:
    from tranibor_api.db.models import Organization
    from tranibor_api.db.session import session_scope

    await _hosted_agent(client, "shared")
    await _hosted_agent(client, "mine", scope="personal")
    await add_member(client, "other@northwind.dev", "contributor")
    await as_user(client, "other@northwind.dev")

    shared = await client.get(_file("shared", "main.py"))
    mine = await client.get(_file("mine", "main.py"))
    await as_user(client, ADMIN)
    async with session_scope(orgs="*") as session:
        session.add(Organization(slug="other", name="Other"))
    stranger = await client.get("/api/v1/orgs/other/agents/shared/versions/1/source?path=main.py")

    assert shared.status_code == 200 and shared.json()["text"] == MAIN, "a member who may read the agent"
    assert mine.status_code == 404, "someone else's personal agent: the same 404 as an absent one"
    assert stranger.status_code == 403, "not a member of the organisation: the 403 of every agent route"


#: Encoded the client keeps as is: a slash, a backslash, an absolute path, a drive, a NUL; and the prompt's
#: own name, which is the spec's and never a file of the zip.
@pytest.mark.parametrize(
    "path",
    [
        "%2E%2E%2Fmain.py",
        "pkg%2F..%2Fmain.py",
        "pkg%5C..%5Cmain.py",
        "..%5Cmain.py",
        "%2Fmain.py",
        "%2F%2Fmain.py",
        "C:%2Fmain.py",
        "main.py%00.txt",
        "instructions.md",
    ],
)
async def test_an_encoded_traversal_or_a_name_outside_the_zip_is_a_404_never_a_file(
    client: AsyncClient, admin: str, store: FakeObjectStore, path: str
) -> None:
    await _hosted_agent(client)

    response = await client.get(_file("triager", path))

    assert response.status_code == 404, (path, response.text)
    assert MAIN not in response.text


async def test_a_symbolic_link_in_a_stored_zip_is_never_followed_nor_served(store: FakeObjectStore) -> None:
    """The upload refuses a link (`read_source`); a zip stored by another way is still read as bytes, never
    as a filesystem, and a link entry is no file of it."""
    import hashlib
    import stat

    from tranibor_api.services.hosted_sources import FileNotInSource, read_source_file, storage_key

    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("main.py", MAIN)
        link = zipfile.ZipInfo("link.py")
        link.external_attr = (stat.S_IFLNK | 0o777) << 16
        archive.writestr(link, "/etc/passwd")
    data = buffer.getvalue()
    sha256 = "sha256:" + hashlib.sha256(data).hexdigest()
    await store.put(storage_key("org-1", sha256), data, "application/zip")

    with pytest.raises(FileNotInSource):
        await read_source_file(store, "org-1", sha256, "link.py")
    assert (await read_source_file(store, "org-1", sha256, "main.py")).text == MAIN


async def test_the_source_is_readable_exactly_by_whoever_reads_the_version(
    client: AsyncClient, admin: str, store: FakeObjectStore
) -> None:
    """The source adds no reader: it follows `getAgentVersion`. A personal agent is read by its owner and by
    the organisation's administrator, for audit (ADR 0348 §13); another member gets the same 404 for the
    version and for its source."""
    await add_member(client, "owner@northwind.dev", "contributor")
    await add_member(client, "peer@northwind.dev", "contributor")
    await as_user(client, "owner@northwind.dev")
    await _hosted_agent(client, "private", scope="personal")
    reads: dict[str, tuple[int, int]] = {}
    for who in ("owner@northwind.dev", ADMIN, "peer@northwind.dev"):
        await as_user(client, who)
        version = await client.get(f"{ORG}/agents/private/versions/1")
        source = await client.get(_file("private", "main.py"))
        reads[who] = (version.status_code, source.status_code)

    assert reads == {
        "owner@northwind.dev": (200, 200),
        ADMIN: (200, 200),
        "peer@northwind.dev": (404, 404),
    }
    from sqlalchemy import select
    from tranibor_api.db.models import AuditLog
    from tranibor_api.db.session import session_scope

    async with session_scope(orgs="*") as session:
        logged = (
            (await session.execute(select(AuditLog.payload).where(AuditLog.action == "agent.read")))
            .scalars()
            .all()
        )
    assert sorted((p["read"], p["version"], p["path"]) for p in logged) == [
        ("source_file", 1, "main.py"),
        ("version", 1, None),
    ], "the administrator's reads are audited, the owner's are not"
