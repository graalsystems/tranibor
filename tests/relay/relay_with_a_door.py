# SPDX-License-Identifier: Apache-2.0
"""The relay of the end-to-end test: `tranibor-relay serve`, plus the door no relay has yet (S89-43).

The relay keeps its pairings in memory and no account page serves the verification URI (ADR 0244, "What is
not built yet"): a user code is approved in the relay's own process. This file runs the relay exactly as its
image does (`server.serve`, from the environment) and adds one thing, a socket on the container's own
loopback where the test says `approve <user code>`, which is what the owner entering the code in their relay
account will be. It changes nothing the relay does with a phone, an agent or a stream.
"""

from __future__ import annotations

import asyncio
import os

from tranibor_sni_relay.passthrough import Relay
from tranibor_sni_relay.server import relay_config, serve

OWNER = "owner@example.test"


async def door(relay: Relay) -> None:
    async def handle(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        words = (await reader.readline()).decode().split()
        try:
            installation = relay.registry.approve(words[1], OWNER) if words[:1] == ["approve"] else None
            writer.write(f"approved {installation.id if installation else '-'}\n".encode())
        except Exception as refused:  # the test reads it
            writer.write(f"refused {type(refused).__name__}\n".encode())
        await writer.drain()
        writer.close()

    await asyncio.start_server(handle, "127.0.0.1", 9999)


asyncio.run(serve(relay_config(os.environ), started=door))
