//! ADR 0243, amendment of 2026-11-30: only exactly `tranibor://connect-claude` does anything.

use tranibor_desktop::deeplink::{asks_for_connect_claude, parse, Link};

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

#[test]
fn the_links_the_app_was_started_with_go_through_the_same_filter() {
    // Cold start on Linux and Windows: the system passes the link in argv, the plugin hands it over as the
    // current links. The filter is the one the running app applies to `on_open_url`.
    assert!(asks_for_connect_claude(["tranibor://connect-claude"]));
    assert!(asks_for_connect_claude(["https://example.org/", "tranibor://connect-claude"]));
    assert!(asks_for_connect_claude(vec!["tranibor://connect-claude".to_owned()]));
    assert!(!asks_for_connect_claude(Vec::<String>::new()));
    assert!(!asks_for_connect_claude(["tranibor://connect-claude?token=abc", "tranibor://enrol", ""]));
}
