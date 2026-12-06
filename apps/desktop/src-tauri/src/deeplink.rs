//! The `tranibor://` scheme (ADR 0243, amendment of 2026-11-30). One link does something, and it carries nothing:
//! exactly `tranibor://connect-claude` opens the native Connect Claude window. The same with a query, a fragment,
//! a path, another case, a port or credentials is ignored, as is every other link.
//!
//! The link is never stored and never logged: this module returns an enum, keeps no copy of the text it was
//! given and puts none in an error.

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Link {
    ConnectClaude,
}

/// What a link asks for; `None` for everything but the exact link (the caller drops it without a word).
pub fn parse(link: &str) -> Option<Link> {
    (link == "tranibor://connect-claude").then_some(Link::ConnectClaude)
}

/// True when any of the links is exactly the one that opens Connect Claude. The single filter both ways a link
/// arrives go through: the running app's `on_open_url`, and the links the app was started with (`get_current`: on
/// Linux and Windows the plugin reads them from argv before any listener exists, so the event is lost).
pub fn asks_for_connect_claude<I, S>(links: I) -> bool
where
    I: IntoIterator<Item = S>,
    S: AsRef<str>,
{
    links.into_iter().any(|link| parse(link.as_ref()) == Some(Link::ConnectClaude))
}
