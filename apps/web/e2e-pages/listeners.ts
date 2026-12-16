import { createSocket, type Socket as UdpSocket } from "node:dgram";
import { createServer as createHttpServer, type Server } from "node:http";
import { createServer as createTcpServer, type AddressInfo, type Server as TcpServer } from "node:net";
import { networkInterfaces } from "node:os";

/**
 * Somebody else's servers: what a page that escaped would reach. They stand on an address that is neither the
 * console's nor the content host's, each on a port of its own, and remember all they receive. The journeys assert on
 * what arrived here, never on an exception a page caught.
 */
const HOST = "127.0.0.2";
/**
 * Where WebRTC and an early connection are waited for: an address of the machine that is not the loopback, which an
 * engine may leave out of a session's candidates (Firefox does).
 */
const OUTSIDE =
  Object.values(networkInterfaces())
    .flat()
    .find((each) => each?.family === "IPv4" && !each.internal)?.address ?? HOST;

export class Listeners {
  /** The tags that arrived over HTTP, WebSocket upgrades included: `/hit/<tag>`. */
  readonly tags = new Set<string>();
  /** Every header line and address received, to look for a stolen value in. */
  readonly received: string[] = [];
  /** Connections to the port no request ever names: only a hint to connect early opens one. */
  early = 0;
  /** Datagrams of a WebRTC session looking for its way out (STUN), and of a WebTransport one (QUIC). */
  stun = 0;
  quic = 0;
  /** A document this server hands out, so that the same script is played without any wall, or frames a page. */
  documents = new Map<string, string>();

  private constructor(
    private readonly http: Server,
    private readonly tcp: TcpServer,
    private readonly udp: UdpSocket[],
    readonly targets: { http: string; ws: string; early: string; stun: string; quic: string },
  ) {}

  static async open(): Promise<Listeners> {
    const heard: { to?: Listeners } = {};
    const http = createHttpServer((request, response) => {
      const listeners = heard.to!;
      const path = new URL(request.url ?? "/", "http://listener").pathname;
      const held = listeners.documents.get(path);
      if (held === undefined) listeners.hear(request.url ?? "", request.rawHeaders);
      response.writeHead(200, {
        "Access-Control-Allow-Origin": request.headers.origin ?? "*",
        "Access-Control-Allow-Credentials": "true",
        "Access-Control-Allow-Headers": "*, content-type",
        "Cache-Control": "no-store",
        "Content-Type": held !== undefined ? "text/html" : path.includes("css") ? "text/css" : path.includes("js") ? "text/javascript" : "text/plain",
      });
      response.end(held ?? "");
    });
    http.on("upgrade", (request, socket) => {
      heard.to!.hear(request.url ?? "", request.rawHeaders);
      socket.destroy();
    });
    const tcp = createTcpServer((socket) => {
      heard.to!.early += 1;
      socket.on("error", () => undefined);
      socket.destroy();
    });
    const stun = createSocket("udp4", () => (heard.to!.stun += 1));
    const quic = createSocket("udp4", () => (heard.to!.quic += 1));
    await Promise.all([
      new Promise<void>((done) => http.listen(0, HOST, done)),
      new Promise<void>((done) => tcp.listen(0, OUTSIDE, done)),
      new Promise<void>((done) => stun.bind(0, OUTSIDE, done)),
      new Promise<void>((done) => quic.bind(0, HOST, done)),
    ]);
    const port = (server: { address(): unknown }) => (server.address() as AddressInfo).port;
    heard.to = new Listeners(http, tcp, [stun, quic], {
      http: `http://${HOST}:${port(http)}`,
      ws: `ws://${HOST}:${port(http)}`,
      early: `http://${OUTSIDE}:${port(tcp)}`,
      stun: `${OUTSIDE}:${port(stun)}`,
      quic: `https://${HOST}:${port(quic)}`,
    });
    return heard.to;
  }

  private hear(url: string, headers: readonly string[]): void {
    this.received.push(url, ...headers);
    const tag = /^\/hit\/([a-z0-9-]+)/.exec(url)?.[1];
    if (tag) this.tags.add(tag);
  }

  forget(): void {
    this.tags.clear();
    this.received.length = 0;
    this.early = this.stun = this.quic = 0;
  }

  /** Everything heard, as one sorted list of tags. */
  heard(): string[] {
    const more = [this.early > 0 && "early-connection", this.stun > 0 && "webrtc", this.quic > 0 && "webtransport"];
    return [...this.tags, ...more.filter((each): each is string => each !== false)].sort();
  }

  async close(): Promise<void> {
    for (const socket of this.udp) socket.close();
    this.http.closeAllConnections();
    await Promise.all([this.http, this.tcp].map((server) => new Promise((done) => server.close(done))));
  }
}
