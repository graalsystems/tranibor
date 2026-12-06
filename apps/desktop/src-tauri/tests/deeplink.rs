//! ADR 0243, amendment of 2026-11-30: only exactly `tranibor://connect-claude` does anything.

use tranibor_desktop::deeplink::{parse, Link};

#[test]
fn exactly_the_link_opens_connect_claude() {
    assert_eq!(parse("tranibor://connect-claude"), Some(Link::ConnectClaude));
}

#[test]
fn any_other_url_or_query_is_ignored() {
    for other in [
        "tranibor://connect-claude?token=abc",
        "tranibor://connect-claude?",
        "tranibor://connect-claude#frag",
        "tranibor://connect-claude/",
        "tranibor://connect-claude/extra",
        "tranibor://connect-claude:80",
        "tranibor://user@connect-claude",
        "tranibor://CONNECT-CLAUDE",
        "TRANIBOR://connect-claude",
        "tranibor:connect-claude",
        "tranibor:///connect-claude",
        " tranibor://connect-claude",
        "tranibor://connect-claude ",
        "tranibor://connect-claude\n",
        "tranibor://connect-claude%00",
        "tranibor://connect-claude.evil.example",
        "tranibor://enrol",
        "tranibor://",
        "tranibor",
        "https://connect-claude",
        "",
    ] {
        assert_eq!(parse(other), None, "{other:?}");
    }
}
