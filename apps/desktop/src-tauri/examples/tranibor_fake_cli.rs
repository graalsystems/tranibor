//! A fake `tranibor` and `tranibor-outpost` for the end-to-end test of the window shell where there is no
//! container engine and no native runner (Windows, S89-49; ADR 0243 section 10). The test copies this file beside
//! the app under the sidecars' names. It is an example and not a binary of the package: a binary would be bundled
//! into the app that ships.
//!
//! It is a small installation in a directory (`TRANIBOR_FAKE_STATE`): `init` makes it, `up` starts it, `down`
//! stops it. It answers with the status fixtures the supervisor's own tests replay (each one validates against
//! `local-status.schema.json`), and the console address of `open` is `TRANIBOR_FAKE_CONSOLE_URL` with a new ticket in its fragment each time.
//!
//! What the test reads back is `calls.log` in that directory: one line per call (the program, its words and how
//! many bytes arrived on standard input), and a `LEAK` line when what arrived on standard input is also in an
//! argument or an environment variable. The log never holds the input itself.

use std::io::{Read, Write};
use std::path::{Path, PathBuf};
use std::process::ExitCode;

const NOT_INITIALISED: &str = include_str!("../tests/fixtures/doctor_not_initialised.json");
const STOPPED: &str = include_str!("../tests/fixtures/status_stopped.json");
const RUNNING: &str = include_str!("../tests/fixtures/status_running.json");
const OPEN: &str = include_str!("../tests/fixtures/open_url.json");
const FIXTURE_URL: &str = "http://127.0.0.1:8700/auth/owner#TICKETCANARY.payload.signature";

fn state_dir() -> PathBuf {
    std::env::var_os("TRANIBOR_FAKE_STATE")
        .map(PathBuf::from)
        .unwrap_or_else(|| std::env::temp_dir().join("tranibor-fake-cli"))
}

fn say(text: &str) {
    println!("{text}");
}

fn fail(text: &str) -> ExitCode {
    eprintln!("{text}");
    ExitCode::from(1)
}

fn log(state: &Path, line: &str) {
    let _ = std::fs::create_dir_all(state);
    if let Ok(mut file) = std::fs::OpenOptions::new().create(true).append(true).open(state.join("calls.log"))
    {
        let _ = writeln!(file, "{line}");
    }
}

fn main() -> ExitCode {
    let state = state_dir();
    let args: Vec<String> = std::env::args().skip(1).collect();
    let mut input = Vec::new();
    // A child started with no standard input gets the null device: this returns at once.
    let _ = std::io::stdin().read_to_end(&mut input);
    let text = String::from_utf8_lossy(&input).trim().to_owned();

    let program =
        if args.first().map(String::as_str) == Some("personal") { "tranibor-outpost" } else { "tranibor" };
    // An argument that repeats the input is written as `<input>`: the log never holds it, even when it leaked.
    let words: Vec<String> = args
        .iter()
        .map(|word| if !text.is_empty() && word.contains(&text) { "<input>".into() } else { word.clone() })
        .collect();
    log(&state, &format!("{program} {} stdin_bytes={}", words.join(" "), input.len()));
    if !text.is_empty() {
        if args.iter().any(|argument| argument.contains(&text)) {
            log(&state, "LEAK argv");
        }
        if std::env::vars_os().any(|(_, value)| value.to_string_lossy().contains(&text)) {
            log(&state, "LEAK environment");
        }
    }

    let initialised = state.join("initialised");
    let up = state.join("up");
    match args.iter().map(String::as_str).collect::<Vec<_>>().as_slice() {
        ["local", "doctor", ..] if !initialised.is_file() => {
            say(NOT_INITIALISED);
            ExitCode::from(1)
        }
        ["local", "doctor", ..] | ["local", "status", ..] => {
            say(if !initialised.is_file() {
                NOT_INITIALISED
            } else if up.is_file() {
                RUNNING
            } else {
                STOPPED
            });
            ExitCode::SUCCESS
        }
        ["local", "init", "--email", email, ..] => {
            let _ = std::fs::create_dir_all(&state);
            match std::fs::write(&initialised, email) {
                Ok(()) => {
                    say("initialised");
                    ExitCode::SUCCESS
                }
                Err(error) => fail(&error.to_string()),
            }
        }
        ["local", "up", ..] if !initialised.is_file() => fail("not initialised: run `tranibor local init`"),
        ["local", "up", ..] => match std::fs::write(&up, "") {
            Ok(()) => {
                say("running");
                ExitCode::SUCCESS
            }
            Err(error) => fail(&error.to_string()),
        },
        ["local", "open", ..] if !up.is_file() => fail("the stack is not running"),
        ["local", "open", ..] => {
            // A new single-use ticket on every call, like the real one: the stub console takes each once.
            let url = match std::env::var("TRANIBOR_FAKE_CONSOLE_URL") {
                Ok(base) => {
                    let counter = state.join("tickets");
                    let number = std::fs::read_to_string(&counter)
                        .ok()
                        .and_then(|n| n.trim().parse::<u32>().ok())
                        .unwrap_or(0)
                        + 1;
                    let _ = std::fs::write(&counter, number.to_string());
                    format!("{base}#FAKETICKET.{number}.signature")
                }
                Err(_) => FIXTURE_URL.to_owned(),
            };
            say(&OPEN.replace(FIXTURE_URL, &url));
            ExitCode::SUCCESS
        }
        ["local", "down", ..] => {
            let _ = std::fs::remove_file(&up);
            say("stopped");
            ExitCode::SUCCESS
        }
        // The runner keeps a subscription token it is given on standard input, and nothing else.
        ["personal", "login", "claude"] | ["local", "runner", "login", "claude"] => {
            if text.is_empty() {
                return fail("nothing was kept: no token was given");
            }
            match std::fs::write(state.join("claude.connected"), "") {
                Ok(()) => ExitCode::SUCCESS,
                Err(error) => fail(&format!("nothing was kept: {error}")),
            }
        }
        _ => fail("the fake CLI does not know this command"),
    }
}
