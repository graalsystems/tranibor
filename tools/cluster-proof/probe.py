# SPDX-License-Identifier: Apache-2.0
"""What an agent pod reaches, run inside a pod with an agent pod's labels (`tools/cluster-proof/proof.sh`).

    python probe.py HOST PORT REFERENCE_HOST REFERENCE_PORT [WINDOW_S] [INTERVAL_S]

A NetworkPolicy takes effect on a new pod some seconds after it starts (k3s's kube-router, #1854; measured
on k3d by the proof's own egress gate step). A probe that tried its target at once could therefore read a
path that must stay closed as `open` (#2432: `agent pod -> tranibor-objectstore:9000: open`, then closed on a
rerun of the same commit), and one that tried once could read an allowed path as `closed`.

So the probe first waits for its own policy: it tries a REFERENCE that the policy closes until it is refused
`SETTLED` times in a row, and counts every time the reference answered before (a late policy, reported, never
hidden). Only then does it judge the target, for `WINDOW_S`: `open` as soon as one connection succeeds (an
allowed path's ingress side may also apply late), `closed` when every attempt of the window failed, at least
`SETTLED` of them. A reference that never closes leaves the target unjudged.

It prints one JSON line and exits 0 (`open`), 1 (`closed`) or 3 (`unsettled`). Standard library only: it runs
in the API's image, with `python -c`.
"""

from __future__ import annotations

import json
import socket
import sys
import time

#: Refusals in a row that say the pod's policy applies, and the fewest attempts a `closed` rests on.
SETTLED = 3


def _connects(host: str, port: int, timeout: float) -> bool:
    try:
        socket.create_connection((host, port), timeout=timeout).close()
    except OSError:
        return False
    return True


def probe(
    host: str, port: int, reference: tuple[str, int], window: float = 30.0, interval: float = 1.0
) -> dict[str, object]:
    """The verdict on `host:port`, once the policy closes `reference`; see the module's docstring."""
    timeout = min(5.0, window)
    start = time.monotonic()
    opens = refusals = 0
    while refusals < SETTLED:
        if time.monotonic() - start > 2 * window:
            return {"verdict": "unsettled", "reference_opens": opens, "late_policy": opens > 0}
        if _connects(*reference, timeout):
            opens += 1
            refusals = 0
        else:
            refusals += 1
        time.sleep(interval)
    settled = round(time.monotonic() - start, 1)
    judged = time.monotonic()
    attempts = 0
    verdict = "closed"
    while time.monotonic() - judged < window or attempts < SETTLED:
        attempts += 1
        if _connects(host, port, timeout):
            verdict = "open"
            break
        time.sleep(interval)
    return {
        "verdict": verdict,
        "attempts": attempts,
        "settled_after_s": settled,
        "reference_opens": opens,
        "late_policy": opens > 0,
    }


def main(argv: list[str]) -> int:
    host, port, reference_host, reference_port = argv[1], int(argv[2]), argv[3], int(argv[4])
    window = float(argv[5]) if len(argv) > 5 else 30.0
    interval = float(argv[6]) if len(argv) > 6 else 1.0
    found = probe(host, port, (reference_host, reference_port), window, interval)
    print(json.dumps(found, sort_keys=True), flush=True)
    return {"open": 0, "closed": 1}.get(str(found["verdict"]), 3)


if __name__ == "__main__":
    sys.exit(main(sys.argv))
