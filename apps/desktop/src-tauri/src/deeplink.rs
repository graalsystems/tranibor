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
