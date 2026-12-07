// The stub console stands in for the stack in the Windows job: it must behave as the real door does with a ticket
// (one use, a session cookie, `/me` refused without it), or the spec would pass on a console that signs anyone in.
import assert from "node:assert/strict";
import { test } from "node:test";
import { OWNER, startStubConsole } from "./stub-console";

test("a ticket opens a session once, and /me is refused without it", async () => {
  const server = await startStubConsole(0);
  const address = server.address();
  assert(address && typeof address === "object");
  const base = `http://127.0.0.1:${address.port}`;
  const post = (ticket: string) =>
    fetch(`${base}/api/v1/auth/owner`, { method: "POST", body: JSON.stringify({ ticket }) });
  try {
    assert.equal((await fetch(`${base}/api/v1/me`)).status, 401);
    assert.equal((await post("not-a-ticket")).status, 401);
    const first = await post("FAKETICKET.1.signature");
    assert.equal(first.status, 204);
    const cookie = (first.headers.get("set-cookie") ?? "").split(";")[0];
    const me = await fetch(`${base}/api/v1/me`, { headers: { cookie } });
    assert.equal(me.status, 200);
    assert.equal(((await me.json()) as { email: string }).email, OWNER);
    assert.equal((await post("FAKETICKET.1.signature")).status, 401, "a ticket is used once");
    assert.equal((await post("FAKETICKET.2.signature")).status, 204, "the next one is a new ticket");
  } finally {
    server.close();
  }
});
