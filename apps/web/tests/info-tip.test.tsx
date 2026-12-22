import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { MyConnectorSecretsCard } from "@/components/accounts/my-connector-secrets";
import { MyLentSubscriptionCard } from "@/components/accounts/my-lent-subscription";
import { httpsLinks, InfoTip, LinkedText } from "@/components/info-tip";
import { api } from "@/lib/api";
import type { MyConnectorSecretList } from "@/lib/types";

/**
 * My account reads at a glance (S91-34): what a card explains beyond its title sits in an (i) that opens on hover,
 * focus or a click, and a plugin's help for a member secret links its `https:` page, nothing else.
 */
vi.mock("@/lib/api", async (importOriginal) => {
  const real = await importOriginal<typeof import("@/lib/api")>();
  return {
    ...real,
    api: {
      ...real.api,
      allProjects: vi.fn(),
      myConnectorSecrets: vi.fn(),
      myLentSubscriptions: vi.fn(),
    },
  };
});

const BOOND = "https://ui.boondmanager.com/boondmanager/my-account/settings";

function wrap(node: React.ReactNode) {
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>{node}</QueryClientProvider>,
  );
}

const bubbleOf = (element: Element) => element.closest("[data-testid='info-tip-bubble']");
const folded = (bubble: Element | null) => /(^| )hidden( |$)/.test(bubble?.className ?? "hidden");

beforeEach(() => {
  cleanup();
  vi.resetAllMocks();
});

describe("an (i) tooltip", () => {
  it("describes its button, opens on a click, and Escape folds it again", () => {
    render(
      <p>
        Title <InfoTip label="About the title">What the title means.</InfoTip>
      </p>,
    );
    const about = screen.getByRole("button", { name: "About the title" });
    expect(about).toHaveAccessibleDescription("What the title means.");
    const bubble = bubbleOf(screen.getByText("What the title means."))!;
    expect(folded(bubble)).toBe(true);
    // Hover and keyboard focus open it through the group's state; the class says which.
    expect(bubble.className).toContain("group-hover/tip:block");
    expect(bubble.className).toContain("group-focus-within/tip:block");
    about.focus();
    expect(document.activeElement).toBe(about);
    fireEvent.click(about);
    expect(about).toHaveAttribute("aria-expanded", "true");
    expect(folded(bubble)).toBe(false);
    fireEvent.keyDown(about, { key: "Escape" });
    expect(about).toHaveAttribute("aria-expanded", "false");
    expect(bubble.className).not.toContain("group-focus-within/tip:block");
    expect(folded(bubble)).toBe(true);
  });
});

describe("a plugin's help text", () => {
  it("links an https address in a new tab that cannot reach back", () => {
    render(<LinkedText text={`In BoondManager, your profile, API section: ${BOOND}.`} />);
    const link = screen.getByRole("link", { name: BOOND });
    expect(link).toHaveAttribute("href", BOOND);
    expect(link).toHaveAttribute("target", "_blank");
    expect(link).toHaveAttribute("rel", "noopener noreferrer");
    // The sentence's full stop is not part of the address.
    expect(document.body.textContent).toBe(`In BoondManager, your profile, API section: ${BOOND}.`);
  });

  it("leaves javascript:, http: and data: addresses as text", () => {
    const text = "Try javascript:alert(1) or http://plain.example/api or data:text/html,hi or https://user:pw@x.example/";
    render(<LinkedText text={text} />);
    expect(screen.queryAllByRole("link")).toHaveLength(0);
    expect(document.body.textContent).toBe(text);
    expect(httpsLinks(text)).toEqual([]);
    expect(httpsLinks(`see (${BOOND}), then save`)).toEqual([BOOND]);
  });
});

function secrets(description: string, set = false): MyConnectorSecretList {
  return {
    items: [
      {
        org: "acme",
        connector: "boondmanager",
        plugin: "boondmanager",
        fields: [{ name: "user_token", title: "Your BoondManager user token", description, set, updated_at: null }],
      },
    ],
  };
}

describe("my secrets for connectors", () => {
  it("links straight to the page the plugin names, and keeps its help in the field's (i)", async () => {
    vi.mocked(api.myConnectorSecrets).mockResolvedValue(
      secrets(`In BoondManager, your user menu > My Boond account, API section. ${BOOND}`),
    );
    wrap(<MyConnectorSecretsCard />);
    const field = await screen.findByTestId("secret-boondmanager-user_token");
    const direct = within(field).getByRole("link", { name: "Where to find it" });
    expect(direct).toHaveAttribute("href", BOOND);
    expect(direct).toHaveAttribute("target", "_blank");
    expect(direct).toHaveAttribute("rel", "noopener noreferrer");
    const about = within(field).getByRole("button", { name: "About Your BoondManager user token" });
    expect(about).toHaveAccessibleDescription(/^In BoondManager, your user menu > My Boond account, API section\./);
    expect(about).toHaveAccessibleDescription(/Until you set it, this connector answers that you are not linked\.$/);
    expect(folded(bubbleOf(within(field).getByText(/^Until you set it/)))).toBe(true);
    // The card's own explanation is behind the (i) next to its title.
    const intro = screen.getByText(/^Some connectors ask each member for a secret of their own/);
    expect(folded(bubbleOf(intro))).toBe(true);
  });

  it("offers no link where the help names none, or only an unsafe one", async () => {
    vi.mocked(api.myConnectorSecrets).mockResolvedValue(secrets("Open javascript:alert(1) or http://boond.example/me", true));
    wrap(<MyConnectorSecretsCard />);
    const field = await screen.findByTestId("secret-boondmanager-user_token");
    expect(within(field).queryAllByRole("link")).toHaveLength(0);
    expect(within(field).getByRole("button", { name: "About Your BoondManager user token" })).toHaveAccessibleDescription(
      "Open javascript:alert(1) or http://boond.example/me",
    );
  });
});

describe("my AI accounts", () => {
  it("says the card's warnings, the token's command and each choice's consequence behind an (i)", async () => {
    vi.mocked(api.myLentSubscriptions).mockResolvedValue({
      open: true,
      items: [{ provider: "anthropic", lent: true, updated_at: "2026-12-13T09:00:00Z" }],
    });
    wrap(<MyLentSubscriptionCard organisations={["acme"]} />);
    await screen.findByTestId("lent-subscription-acme-anthropic");
    for (const [label, explanation] of [
      ["About My AI accounts", /the platform does not mask secrets or personal data in them\./],
      ["About Token of your Claude subscription", /^Run `claude setup-token` on your machine and paste what it prints\.$/],
      ["How the test works", /^Sends Claude one short message:/],
      ["About Use it for", /^A run is yours in your personal space/],
      ["About Also answer my questions in Ask", /^For the discussions whose model is a Claude one/],
      ["About Keep for myself", /^Past it, your next runs and answers use the organisation's model/],
    ] as const) {
      const about = screen.getByRole("button", { name: label });
      expect(about).toHaveAccessibleDescription(explanation);
      expect(folded(document.getElementById(about.getAttribute("aria-describedby")!))).toBe(true);
    }
    // The (i)'s name does not contain the button's: a search for "Check" finds the button alone (e2e my-ai-accounts).
    expect(screen.getAllByRole("button", { name: /check/i })).toHaveLength(1);
    // The status next to Check says only what happened: nothing yet.
    const status = screen.getByRole("button", { name: "Check" }).parentElement!.querySelector("[role='status']")!;
    expect(status.textContent).toBe("");
  });
});
