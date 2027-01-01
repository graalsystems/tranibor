/**
 * The front end talks to the Tranibor API only. In development, `/api/v1` is relayed to the
 * local API (or to the Prism mock) to avoid any CORS configuration.
 *
 * In `.mjs` and not `.ts`: `next start` loads this file at startup, and for a `.ts` it needs
 * the `typescript` package. The production image ships only the `dependencies`, so it tried to
 * install TypeScript when the container started, and failed on "Failed to load
 * next.config.ts". The JSDoc below keeps the typing in the editor and in `tsc`.
 */
const apiUrl = process.env.TRANIBOR_API_URL ?? "http://localhost:8000";

/** @type {import("next").NextConfig} */
const nextConfig = {
  reactStrictMode: true,
  poweredByHeader: false,
  typedRoutes: false,
  // Next 16.4 makes `next dev` write (and keep current) a managed block in `AGENTS.md` when it sees
  // a coding agent, which dirties a tracked file. Off: `AGENTS.md` is ours, and Next removes the
  // block if it finds one (`tests/web/test_agents_md_is_ours.py`).
  agentRules: false,
  experimental: {
    // Next 16.5 writes a second managed block into `AGENTS.md` ("Next.js upgrade reminders") under its own
    // option, which `agentRules: false` does not cover (#3138). Off for the same reason, held by the same test.
    agentUpgrade: false,
    optimizePackageImports: ["@tanstack/react-query"],
    // Turbopack merged every module under 200 kB into the chunk of each route that used it: the
    // glossary, the integrations page, the confirmation dialog or the schema form were shipped four
    // to nine times — 160 kB of copies, measured on 2026-10-13. Small modules now stay in chunks of
    // their own, shared by the routes: a page loads a few more files, of the same total size, and
    // the build ships about 145 kB less (bundle budget, `scripts/bundle-budget.mjs`).
    // 2026-12-02: 5 kB -> 1 kB. Main measured 2819 kB, 19 kB over the budget, with modules of 1 to 5 kB
    // still copied into several chunks; at 1 kB the same code measures 2657 kB (2643 at 1 byte, 3432 at
    // 50 kB / 20 kB), for about 25 more small files. The budget stays at 2800 kB.
    // 2026-12-08 (#2717): 1 kB -> 1 byte. Main measured 3888 kB against 3900 with the modules of 1 to 2 kB
    // (the effort words, the token hook, the organisation page header, the imported badge…) copied into
    // six to eight chunks each; at 1 byte the same code measures 26 kB less, with the same number of files.
    turbopackChunking: { maxMergeChunkSize: 1, minChunkSize: 1 },
  },
  // A live build does not ship the demo fixtures: the bundler emits the chunk of every `import()`
  // it sees, even behind `IS_MOCK` — 80 kB of fake data in every live console. The demo build
  // (`NEXT_PUBLIC_API_MODE=mock`) keeps them.
  turbopack: {
    ...(process.env.NEXT_PUBLIC_API_MODE === "mock"
      ? {}
      : { resolveAlias: { "@/mocks/data": "./src/mocks/absent.ts", "@/mocks/live": "./src/mocks/absent.ts", "@/mocks/apps": "./src/mocks/absent.ts" } }),
    // The message modules ship shorter than they are written (#2717, ADR 0274): the English keys share their
    // prefix, and the French ones are a list in the order of the English keys, which ship anyway.
    // `scripts/catalogue-loader.mjs`.
    rules: {
      "*.ts": {
        condition: {
          path: /src[\\/]lib[\\/]i18n[\\/](messages[\\/]\w+\.)?(en|fr)\.ts$/,
        },
        loaders: ["./scripts/catalogue-loader.mjs"],
      },
    },
  },
  async rewrites() {
    return [
      { source: "/api/v1/:path*", destination: `${apiUrl}/api/v1/:path*` },
      // The MCP gate of external clients (ADR 0030). In production, the Ingress sends it to the API;
      // in development, the relay avoids having two origins to configure in a client.
      { source: "/mcp", destination: `${apiUrl}/mcp` },
      { source: "/mcp/:path*", destination: `${apiUrl}/mcp/:path*` },
      // The A2A door (ADR 0078): an outside agent's card and task calls.
      { source: "/a2a/:path*", destination: `${apiUrl}/a2a/:path*` },
      // The CLI served by the instance (S62-08): its manifest, its binaries and the install scripts.
      { source: "/downloads/:path*", destination: `${apiUrl}/downloads/:path*` },
      { source: "/cli/install.sh", destination: `${apiUrl}/cli/install.sh` },
      { source: "/cli/install.ps1", destination: `${apiUrl}/cli/install.ps1` },
      // Its OAuth metadata (RFC 9728), read by claude.ai before it connects.
      {
        source: "/.well-known/oauth-protected-resource/:path*",
        destination: `${apiUrl}/.well-known/oauth-protected-resource/:path*`,
      },
    ];
  },
  // An ontology proposal has been a core action since S20-08, under the SAME identifier: the
  // "proposals" page merged into the actions page (S20-10), and a decision link issued before —
  // through the MCP gate, in an email — still leads to the right page, which still reads the action
  // after the ontology itself was removed (ADR 0181, O4-1).
  async redirects() {
    return [
      // `/` is the home again (OR-1205-02): the Ask box as its hero, what waits, where the person left off. It
      // redirected to `/ask` from 2026-12-05 (S63-104); the projects list stays at `/projects`.
      { source: "/p/:slug/proposals", destination: "/p/:slug/actions", permanent: true },
      { source: "/p/:slug/proposals/:id", destination: "/p/:slug/actions/:id", permanent: true },
      // The decisions box became the inbox (S23-02): tickets AND actions that wait for someone.
      { source: "/approvals", destination: "/inbox", permanent: true },
      // The discussions are Ask's left column now (S63-55): the old list and a conversation's page lead to
      // it, the id and the query (`?assistant=org/slug`) kept.
      { source: "/conversations", destination: "/ask", permanent: true },
      { source: "/conversations/:id", destination: "/ask/:id", permanent: true },
      // The workflow catalogue is the workflow library (S55-04): the word read as French.
      { source: "/p/:slug/workflows/catalogue", destination: "/p/:slug/workflows/library", permanent: true },
      // The organisation's catalogues followed (S55-15): MCP servers, connector types, plugins and the
      // skills one live under `library`; a sub-path and the query (`?q=`) are kept.
      { source: "/catalogue/:path*", destination: "/library/:path*", permanent: true },
      { source: "/skills/catalogue/:path*", destination: "/skills/library/:path*", permanent: true },
      // The administration's path of the MCP catalogue (ADR 0074), a page that only redirected until S55-15.
      { source: "/admin/connectors/catalogue", destination: "/connectors/mcp-servers", permanent: true },
      // One Connectors space (2026-12-02): what is installed, the MCP servers and the connector types, which
      // lived in the administration and in the library, are its three tabs; the query (`?type=`, `?q=`) kept.
      { source: "/admin/connectors", destination: "/connectors/installed", permanent: true },
      { source: "/library/mcp-servers", destination: "/connectors/mcp-servers", permanent: true },
      { source: "/library/connectors", destination: "/connectors/types", permanent: true },
      // A workflow opens on its graph (S55-06): the map is the workflow's page, its query (`?view=list`) kept.
      { source: "/p/:slug/workflows/:name/map", destination: "/p/:slug/workflows/:name", permanent: true },
    ];
  },
  async headers() {
    return [
      {
        source: "/:path*",
        headers: [
          { key: "X-Content-Type-Options", value: "nosniff" },
          { key: "Referrer-Policy", value: "strict-origin-when-cross-origin" },
          // The Content-Security-Policy is set by `src/proxy.ts`, with one nonce per request.
        ],
      },
    ];
  },
};

export default nextConfig;
