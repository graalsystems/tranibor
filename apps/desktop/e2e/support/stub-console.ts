// The console of the fake installation (mode `fake`): a loopback page that does what the real door does with an
// owner ticket, as far as the window under test can tell. It is not the web app; it stands where the stack
// stands when no container engine exists (Windows runners). The ticket is single-use, like the real one.
import { createServer, type Server } from "node:http";

const TICKET = /^FAKETICKET\.\d+\.signature$/;
export const OWNER = "owner@fake.invalid";

const PAGE = `<!doctype html><title>Tranibor console (fake)</title>
<h1 id="state">Signing in...</h1>
<script>
  const ticket = location.hash.slice(1);
  history.replaceState(null, "", "/");
  fetch("/api/v1/auth/owner", {
    method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify({ ticket }),
  }).then((answer) => answer.ok ? fetch("/api/v1/me").then((me) => me.json()) : Promise.reject(answer.status))
    .then((me) => { document.getElementById("state").textContent = "Signed in as " + me.email; })
    .catch((why) => { document.getElementById("state").textContent = "Refused " + why; });
</script>`;

/** Starts the stub on 127.0.0.1:`port`. Resolves with the server once it listens. */
export function startStubConsole(port: number): Promise<Server> {
  let session: string | undefined;
  const spent = new Set<string>();
  const server = createServer((request, response) => {
    const url = request.url ?? "/";
    if (url.startsWith("/api/v1/auth/owner") && request.method === "POST") {
      let body = "";
      request.on("data", (chunk) => (body += chunk));
      request.on("end", () => {
        let ticket = "";
        try {
          ticket = String((JSON.parse(body) as { ticket?: unknown }).ticket);
        } catch {
          ticket = "";
        }
        if (!TICKET.test(ticket) || spent.has(ticket)) {
          response.writeHead(401).end();
          return;
        }
        spent.add(ticket);
        session = Math.random().toString(16).slice(2);
        response.writeHead(204, { "set-cookie": `tranibor_session=${session}; Path=/; HttpOnly; SameSite=Strict` });
        response.end();
      });
      return;
    }
    if (url.startsWith("/api/v1/me")) {
      const signedIn = session !== undefined && (request.headers.cookie ?? "").includes(`tranibor_session=${session}`);
      response.writeHead(signedIn ? 200 : 401, { "content-type": "application/json" });
      response.end(JSON.stringify(signedIn ? { id: "owner", email: OWNER } : { detail: "not signed in" }));
      return;
    }
    response.writeHead(200, { "content-type": "text/html" }).end(PAGE);
  });
  return new Promise((resolve, reject) => {
    server.once("error", reject);
    server.listen(port, "127.0.0.1", () => resolve(server));
  });
}
