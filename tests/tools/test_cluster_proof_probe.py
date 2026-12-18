"""`tools/cluster-proof/probe.py` (#2432): an agent pod's reach is judged once its own policy applies.

On k3d an agent pod once reached the object store, which its NetworkPolicy closes, and the same commit
passed on a rerun: the probe tried at once, before the new pod's policy took effect. The probe now waits
until a known-closed reference is refused several times in a row, says when the reference answered before
(a late policy), and only then judges its target. Run here against local sockets: a listener that answers
once and then is gone stands for a policy that applies late.
"""

from __future__ import annotations

import json
import pathlib
import socket
import subprocess
import sys
import threading
from collections.abc import Iterator

import pytest

PROBE = pathlib.Path(__file__).resolve().parents[2] / "tools" / "cluster-proof" / "probe.py"
LOCAL = "127.0.0.1"
#: A short window and interval: the verdict's rules, not the cluster's timings.
FAST = ("1", "0.05")


def _closed_port() -> int:
    with socket.socket() as sock:
        sock.bind((LOCAL, 0))
        return int(sock.getsockname()[1])


@pytest.fixture
def listening() -> Iterator[int]:
    """A port that stays open."""
    with socket.socket() as server:
        server.bind((LOCAL, 0))
        server.listen(16)
        yield int(server.getsockname()[1])


@pytest.fixture
def open_once() -> Iterator[int]:
    """A port that accepts one connection and is closed after it: a policy that applies late."""
    server = socket.socket()
    server.bind((LOCAL, 0))
    server.listen(1)

    def accept_once() -> None:
        connection, _ = server.accept()
        connection.close()
        server.close()

    thread = threading.Thread(target=accept_once, daemon=True)
    thread.start()
    yield int(server.getsockname()[1])
    thread.join(timeout=5)


def _probe(port: int, reference: int) -> tuple[int, dict[str, object]]:
    # As proof.sh runs it in the pod: the file's text through `python -c`.
    done = subprocess.run(
        [sys.executable, "-c", PROBE.read_text(), LOCAL, str(port), LOCAL, str(reference), *FAST],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    return done.returncode, json.loads(done.stdout.strip().splitlines()[-1])


def test_an_early_open_then_closures_is_a_late_policy_and_the_target_is_judged_after(open_once: int) -> None:
    status, found = _probe(_closed_port(), open_once)
    assert (status, found["verdict"]) == (1, "closed")
    assert found["late_policy"] is True and found["reference_opens"] == 1
    assert int(str(found["attempts"])) >= 3, "a closed verdict rests on several refusals"


def test_a_target_that_stays_open_is_open(listening: int) -> None:
    status, found = _probe(listening, _closed_port())
    assert (status, found["verdict"], found["late_policy"]) == (0, "open", False)


def test_a_reference_that_never_closes_leaves_the_target_unjudged(listening: int) -> None:
    status, found = _probe(_closed_port(), listening)
    assert (status, found["verdict"]) == (3, "unsettled")
    assert int(str(found["reference_opens"])) > 0
