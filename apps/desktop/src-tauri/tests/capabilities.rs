//! ADR 0243 section 7: the console window gets no IPC. This reads every file of `src-tauri/capabilities/` and
//! fails on a `remote` entry, the console window's label, a wildcard window or a permission outside the closed
//! list of the app's own commands; and it tests the one function that decides where the console may navigate.

use serde_json::Value;
use std::fs;
use tranibor_desktop::navigation::{console_origin, decide, Navigation};

/// The label of the window that loads the console (`main.rs` creates it under this name).
const CONSOLE_WINDOW: &str = "console";

/// The windows the app ships itself, each with its own page bundled in the app.
const OWN_WINDOWS: [&str; 3] = ["connect-claude", "hosted", "welcome"];

/// The closed list: the app's own commands (`build.rs`), and nothing of a plugin.
const PERMISSIONS: [&str; 5] = [
    "allow-submit-owner-email",
    "allow-submit-claude-token",
    "allow-close-window",
    "allow-join-hosted",
    "allow-hosted-state",
];

fn capability_files() -> Vec<(String, Value)> {
    let directory = format!("{}/capabilities", env!("CARGO_MANIFEST_DIR"));
    let mut files: Vec<_> = fs::read_dir(&directory)
        .expect("src-tauri/capabilities/")
        .map(|entry| entry.unwrap().path())
        .filter(|path| path.extension().is_some_and(|extension| extension == "json"))
        .map(|path| {
            let text = fs::read_to_string(&path).unwrap();
            (path.display().to_string(), serde_json::from_str(&text).unwrap())
        })
        .collect();
    files.sort_by(|left, right| left.0.cmp(&right.0));
    assert!(!files.is_empty(), "no capability file: Tauri would grant the default set to every window");
    files
}

#[test]
fn no_capability_names_the_console_window_or_a_remote_url() {
    for (path, capability) in capability_files() {
        let object = capability.as_object().unwrap_or_else(|| panic!("{path}: not an object"));
        assert!(!object.contains_key("remote"), "{path}: a `remote` entry gives a web origin IPC");
        assert!(!object.contains_key("webviews"), "{path}: capabilities name windows, not webviews");
        let windows =
            object.get("windows").and_then(Value::as_array).unwrap_or_else(|| panic!("{path}: no `windows`"));
        assert!(!windows.is_empty(), "{path}: an empty list of windows");
        for window in windows {
            let label = window.as_str().unwrap_or_else(|| panic!("{path}: a window label is a string"));
            assert_ne!(label, CONSOLE_WINDOW, "{path}: the console window has no capability");
            assert!(!label.contains('*'), "{path}: `{label}` is a wildcard window");
            assert!(OWN_WINDOWS.contains(&label), "{path}: `{label}` is not a window the app ships");
        }
    }
}

#[test]
fn the_permissions_are_the_closed_list_of_the_apps_own_commands() {
    for (path, capability) in capability_files() {
        let permissions =
            capability["permissions"].as_array().unwrap_or_else(|| panic!("{path}: no permissions"));
        assert!(!permissions.is_empty(), "{path}");
        for permission in permissions {
            let permission =
                permission.as_str().unwrap_or_else(|| panic!("{path}: a permission is a string"));
            assert!(PERMISSIONS.contains(&permission), "{path}: `{permission}` is not in the closed list");
        }
        for banned in ["shell", "fs", "http", "process", "opener", "core:"] {
            let text = capability.to_string();
            assert!(!text.contains(&format!("\"{banned}")), "{path}: `{banned}` is granted");
        }
    }
}

#[test]
fn the_configuration_declares_no_window_and_no_remote_capability() {
    let text = fs::read_to_string(format!("{}/tauri.conf.json", env!("CARGO_MANIFEST_DIR"))).unwrap();
    let configuration: Value = serde_json::from_str(&text).unwrap();
    let windows = configuration["app"]["windows"].as_array().expect("app.windows");
    assert!(windows.is_empty(), "windows are created by main.rs, each under its own label");
    let csp = configuration["app"]["security"]["csp"].as_str().expect("a content security policy");
    assert!(csp.contains("default-src 'self'"), "{csp}");
    for forbidden in ["http:", "https:", "*", "unsafe-eval", "unsafe-inline"] {
        assert!(!csp.contains(forbidden), "csp holds `{forbidden}`: {csp}");
    }
    assert_eq!(configuration["app"]["withGlobalTauri"], Value::Bool(false));
}

#[test]
fn the_bundled_pages_load_nothing_remote() {
    for page in ["welcome.html", "connect-claude.html", "hosted.html"] {
        let path = format!("{}/../ui/{page}", env!("CARGO_MANIFEST_DIR"));
        let html = fs::read_to_string(&path).unwrap_or_else(|error| panic!("{path}: {error}"));
        assert!(!html.contains("http://") && !html.contains("https://"), "{page} names a remote address");
        assert!(html.contains("Content-Security-Policy") && html.contains("default-src 'self'"), "{page}");
    }
}

#[test]
fn the_console_window_stays_on_the_loopback_origin() {
    let console = console_origin("http://127.0.0.1:8700/auth/owner#ticket").expect("a loopback console");
    assert_eq!(decide(&console, "http://127.0.0.1:8700/work"), Navigation::Allow);
    assert_eq!(decide(&console, "http://127.0.0.1:8700"), Navigation::Allow);
    for elsewhere in [
        "http://127.0.0.1:8701/",
        "https://127.0.0.1:8700/",
        "http://localhost:8700/",
        "http://127.0.0.1.evil.example/",
        "http://127.0.0.1:8700@evil.example/",
        "http://user:pw@127.0.0.1:8700/",
        "http://user@127.0.0.1:8700/x",
        "https://example.org/docs",
    ] {
        assert_eq!(decide(&console, elsewhere), Navigation::OpenInBrowser, "{elsewhere}");
    }
    for never in [
        "file:///etc/passwd",
        "javascript:alert(1)",
        "data:text/html,x",
        "tauri://localhost/",
        "ipc://localhost/",
        "not a url",
        "",
    ] {
        assert_eq!(decide(&console, never), Navigation::Refuse, "{never}");
    }
}

#[test]
fn only_a_loopback_address_without_credentials_opens_the_console_window() {
    assert!(console_origin("http://127.0.0.1:8700/").is_some());
    assert!(console_origin("http://localhost:8700/").is_some());
    assert!(console_origin("http://[::1]:8700/").is_some());
    for refused in [
        "https://example.org/",
        "http://192.168.1.2:8700/",
        "http://127.0.0.1.evil.example/",
        "http://user:pw@127.0.0.1:8700/",
        "file:///x",
        "javascript:1",
        "",
    ] {
        assert!(console_origin(refused).is_none(), "{refused}");
    }
}
