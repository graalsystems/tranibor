//! The supervisor (ADR 0243 section 6). It knows the installation only through its sidecars' `--json`, holds no
//! session and calls no route of the platform's API.
//!
//! First launch: `doctor` (a missing Docker or Podman is explained), `init`, `up`, then `open --print-url` for the
//! console's URL with its owner ticket. Afterwards the tray polls `status`; when the runner is down the supervisor
//! runs `up` again, a bounded number of times in a row, so a runner that cannot start is shown and not hammered.

use crate::navigation;
use crate::sidecar::{Output, Program, Sidecar};
use crate::status::{LocalStatus, RunnerState, StackState};
use std::path::{Path, PathBuf};

/// `up` is run again this many times in a row for a runner that stays down; `retry` starts the count again.
pub const RESTARTS_IN_A_ROW: u32 = 3;

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Step {
    Doctor,
    Init,
    Up,
    Open,
    Status,
    Down,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub enum Failure {
    /// No container engine answered (or Compose v1): what `doctor` said, to show as it is.
    NoEngine(String),
    /// First launch needs the owner's address, which the app asks for in its own window.
    NeedsOwnerEmail,
    /// A command ended with a failure; the last line of what it said.
    Command { step: Step, detail: String },
    /// A command's answer is not the document of `local-status.schema.json`.
    Unreadable { step: Step, detail: String },
    /// The sidecar could not be started at all.
    NotStarted { step: Step, detail: String },
}

impl Failure {
    /// The words shown to the person. They name what failed and never repeat a URL with a ticket.
    pub fn explain(&self) -> String {
        match self {
            Failure::NoEngine(detail) => format!(
                "Tranibor needs Docker (Docker Engine or Docker Desktop with Compose v2) or Podman, and none answered: {detail}"
            ),
            Failure::NeedsOwnerEmail => "Tranibor needs the owner's e-mail address to set this installation up.".into(),
            Failure::Command { step, detail } => format!("`{}` failed: {detail}", name(*step)),
            Failure::Unreadable { step, detail } => {
                format!("`{}` answered something this app cannot read ({detail}); the app and its sidecar must be of the same release.", name(*step))
            }
            Failure::NotStarted { step, detail } => format!("`{}` could not be started: {detail}", name(*step)),
        }
    }
}

fn name(step: Step) -> &'static str {
    match step {
        Step::Doctor => "tranibor local doctor",
        Step::Init => "tranibor local init",
        Step::Up => "tranibor local up",
        Step::Open => "tranibor local open",
        Step::Status => "tranibor local status",
        Step::Down => "tranibor local down",
    }
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Launch {
    pub status: LocalStatus,
    /// The console's loopback URL with a single-use owner ticket: opened once, never stored, never logged.
    pub console_url: String,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub enum Restart {
    /// The runner was down; `up` brought it back.
    Done,
    /// The runner was down; `up` failed (the reason).
    Failed(String),
    /// The runner is down and `up` already failed this many times in a row: waiting for `retry`.
    GaveUp,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Tick {
    pub status: LocalStatus,
    pub restart: Option<Restart>,
}

pub struct Supervisor<S: Sidecar> {
    sidecar: S,
    windows: bool,
    data_dir: Option<PathBuf>,
    runner_binary: Option<PathBuf>,
    failed_restarts: u32,
}

impl<S: Sidecar> Supervisor<S> {
    /// `runner_binary`: the app's own `tranibor-outpost` sidecar, passed to `up` (it is checked against the stack's
    /// manifest like a download). It is ignored on Windows, which has no native runner (ADR 0262 section 10).
    pub fn new(sidecar: S, windows: bool, data_dir: Option<PathBuf>, runner_binary: Option<PathBuf>) -> Self {
        Self { sidecar, windows, data_dir, runner_binary, failed_restarts: 0 }
    }

    fn local(&self, words: &[&str]) -> Vec<String> {
        let mut args: Vec<String> = ["local"].iter().chain(words).map(|word| (*word).to_owned()).collect();
        if let Some(directory) = &self.data_dir {
            args.push("--data-dir".into());
            args.push(directory.to_string_lossy().into_owned());
        }
        args
    }

    fn run(&self, step: Step, args: &[String]) -> Result<Output, Failure> {
        self.sidecar
            .run(Program::Tranibor, args, None)
            .map_err(|error| Failure::NotStarted { step, detail: error.kind().to_string() })
    }

    /// A step that must succeed.
    fn must(&self, step: Step, words: &[&str]) -> Result<Output, Failure> {
        let done = self.run(step, &self.local(words))?;
        if done.success() {
            Ok(done)
        } else {
            Err(Failure::Command { step, detail: last_line(&done) })
        }
    }

    /// A document of the schema. `doctor` prints it and exits 1 on a failed check, so the exit code does not
    /// decide: what the command printed does.
    fn document(&self, step: Step, words: &[&str]) -> Result<(LocalStatus, Output), Failure> {
        let done = self.run(step, &self.local(words))?;
        match LocalStatus::parse(&done.stdout) {
            Ok(status) => Ok((status, done)),
            Err(_) if !done.success() => Err(Failure::Command { step, detail: last_line(&done) }),
            Err(detail) => Err(Failure::Unreadable { step, detail }),
        }
    }

    /// Doctor, init, up, then the console's URL.
    pub fn first_launch(&self, owner_email: Option<&str>) -> Result<Launch, Failure> {
        let (diagnosis, _) = self.document(Step::Doctor, &["doctor", "--json"])?;
        if let Some(engine) = diagnosis.checks.iter().find(|check| check.name == "engine" && !check.ok) {
            return Err(Failure::NoEngine(engine.detail.clone()));
        }
        if diagnosis.stack.state == StackState::NotInitialised {
            let email = owner_email.ok_or(Failure::NeedsOwnerEmail)?;
            self.must(Step::Init, &["init", "--email", email])?;
        }
        let (status, _) = self.document(Step::Status, &["status", "--json"])?;
        if !(status.stack.state == StackState::Running && status.runner.state == RunnerState::Running) {
            self.up()?;
        }
        self.open()
    }

    fn up(&self) -> Result<(), Failure> {
        let binary = if self.windows { None } else { self.runner_binary.as_ref() };
        let mut words = vec!["up"];
        let path;
        if let Some(binary) = binary {
            path = binary.to_string_lossy().into_owned();
            words.push("--runner-binary");
            words.push(&path);
        }
        self.must(Step::Up, &words).map(|_| ())
    }

    /// The console's URL, with a fresh single-use ticket. It must be a loopback address: anything else is refused.
    pub fn open(&self) -> Result<Launch, Failure> {
        let (status, _) = self.document(Step::Open, &["open", "--print-url", "--json"])?;
        match status.open_url.clone() {
            Some(url) if navigation::console_origin(&url).is_some() => {
                Ok(Launch { status, console_url: url })
            }
            _ => Err(Failure::Unreadable { step: Step::Open, detail: "no loopback console address".into() }),
        }
    }

    /// One look at the installation, for the tray. A runner that is down while the stack is up gets `up` again.
    pub fn tick(&mut self) -> Result<Tick, Failure> {
        let (status, _) = self.document(Step::Status, &["status", "--json"])?;
        let down = status.stack.state == StackState::Running && status.runner.state == RunnerState::Stopped;
        if !down {
            self.failed_restarts = 0;
            return Ok(Tick { status, restart: None });
        }
        if self.failed_restarts >= RESTARTS_IN_A_ROW {
            return Ok(Tick { status, restart: Some(Restart::GaveUp) });
        }
        let restart = match self.up() {
            Ok(()) => {
                self.failed_restarts = 0;
                Restart::Done
            }
            Err(failure) => {
                self.failed_restarts += 1;
                Restart::Failed(failure.explain())
            }
        };
        let status = match self.document(Step::Status, &["status", "--json"]) {
            Ok((fresh, _)) => fresh,
            Err(_) => status,
        };
        Ok(Tick { status, restart: Some(restart) })
    }

    /// The person's gesture after a failure: the count starts again.
    pub fn retry(&mut self) {
        self.failed_restarts = 0;
    }

    /// On quit: the stack is stopped, or left running, by the setting (the runner first, as `down` does).
    pub fn quit(&self, stop_the_stack: bool) -> Result<(), Failure> {
        stop_on_quit(&self.sidecar, self.data_dir.as_deref(), stop_the_stack)
    }
}

/// `quit` without the supervisor: it needs only the sidecar and the setting. The window shell keeps the supervisor
/// behind a lock that a first launch holds for the whole of `up` (minutes), and Quit must not queue behind it.
pub fn stop_on_quit<S: Sidecar>(
    sidecar: &S,
    data_dir: Option<&Path>,
    stop_the_stack: bool,
) -> Result<(), Failure> {
    if !stop_the_stack {
        return Ok(());
    }
    let mut args: Vec<String> = vec!["local".into(), "down".into()];
    if let Some(directory) = data_dir {
        args.push("--data-dir".into());
        args.push(directory.to_string_lossy().into_owned());
    }
    let step = Step::Down;
    let done = sidecar
        .run(Program::Tranibor, &args, None)
        .map_err(|error| Failure::NotStarted { step, detail: error.kind().to_string() })?;
    if done.success() {
        Ok(())
    } else {
        Err(Failure::Command { step, detail: last_line(&done) })
    }
}

fn last_line(done: &Output) -> String {
    let said = if done.stderr.trim().is_empty() { &done.stdout } else { &done.stderr };
    said.lines().rev().find(|line| !line.trim().is_empty()).unwrap_or("no message").trim().to_owned()
}

/// What the tray shows: one line each for the stack, the runner and the relay.
pub fn tray_lines(status: &LocalStatus) -> [String; 3] {
    let stack = match status.stack.state {
        StackState::NotInitialised => "Not set up",
        StackState::Unavailable => "No container engine",
        StackState::Stopped => "Stopped",
        StackState::Starting => "Starting",
        StackState::Running => "Running",
        StackState::Degraded => "Degraded",
    };
    let runner = match status.runner.state {
        RunnerState::NotInstalled => "not installed",
        RunnerState::NotEnrolled => "not enrolled",
        RunnerState::PendingApproval => "waiting for approval",
        RunnerState::Stopped => "stopped",
        RunnerState::Running => "running",
        RunnerState::Disconnected => "not seen by the stack",
    };
    let relay = match (&status.relay.hostname, status.relay.enabled) {
        (Some(host), true) => format!("Relay: {host}"),
        _ if status.relay.pairing.is_some() => "Relay: pairing".to_owned(),
        _ => "Relay: off".to_owned(),
    };
    [format!("Stack: {stack}"), format!("Runner: {runner}"), relay]
}
