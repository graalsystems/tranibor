//! Where the console window may go (ADR 0243 section 7): the loopback origin it was opened on, and nothing else.
//! Any other address opens in the system browser. The console is code the platform serves, so it stays a page.

use url::{Host, Url};

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Navigation {
    /// The console's own origin: the WebView follows it.
    Allow,
    /// Another web address: the system browser opens it, the WebView does not.
    OpenInBrowser,
    /// Anything that is not a web address (`file:`, `tauri:`, `javascript:`, `data:`, ...): nothing happens.
    Refuse,
}

fn is_loopback(url: &Url) -> bool {
    match url.host() {
        Some(Host::Ipv4(address)) => address.is_loopback(),
        Some(Host::Ipv6(address)) => address.is_loopback(),
        Some(Host::Domain(name)) => name.eq_ignore_ascii_case("localhost"),
        None => false,
    }
}

/// The URL the console window may be opened on: `http(s)` on the loopback, without credentials.
pub fn console_origin(url: &str) -> Option<Url> {
    let parsed = Url::parse(url).ok()?;
    let web = matches!(parsed.scheme(), "http" | "https");
    (web && is_loopback(&parsed) && parsed.username().is_empty() && parsed.password().is_none())
        .then_some(parsed)
}

/// The one function that decides where the console window navigates.
pub fn decide(console: &Url, target: &str) -> Navigation {
    let Ok(target) = Url::parse(target) else {
        return Navigation::Refuse;
    };
    match target.scheme() {
        "http" | "https" => {
            if target.origin() == console.origin() && target.username().is_empty() {
                Navigation::Allow
            } else {
                Navigation::OpenInBrowser
            }
        }
        _ => Navigation::Refuse,
    }
}
