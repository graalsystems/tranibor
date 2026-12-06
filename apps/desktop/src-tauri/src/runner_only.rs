//! The runner-only mode (S89-88, ADR 0243 section 6, ADR 0262 sections 2 and 10): the app joins a hosted deployment
//! as a person's own runner and starts no stack. No `tranibor` sidecar is ever started here, no container engine
//! command, and no console window is opened (so no IPC is given to a page the platform serves).
//!
//! The steps, all through the app's own `tranibor-outpost` sidecar:
//!
//! 1. [`Target::parse`]: the platform's https address (http only on the loopback) and the organisation;
//! 2. [`RunnerOnly::enrol`]: `personal enrol --url --org --json` (the device flow). Its `pending` line is shown to the
//!    person natively and its verification address is handed to the caller to open in the system browser, once it
//!    is checked to be the platform's own; the person signs in afresh there and compares the fingerprint;
//! 3. [`RunnerOnly::write_policy`]: the daemon's policy from the enrolment's answer only (`control_plane`,
//!    `door_keys`), docker mode, no endpoint;
//! 4. [`RunnerOnly::start`] and [`RunnerOnly::tick`]: `run`, supervised and restarted a bounded number of times;
//! 5. [`RunnerOnly::health`]: `doctor --json`, whether Claude is connected;
//! 6. [`RunnerOnly::connect_claude`]: `personal login claude`, the token on standard input only.
//!
//! Windows has no native runner (ADR 0262 section 10): [`RunnerOnly::new`] refuses it there.

use crate::connect_claude;
use crate::sidecar::{Launcher, Process, Program, Sidecar};
use serde::Deserialize;
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicBool, AtomicU32, Ordering};
use std::sync::Arc;
use url::{Host, Url};

/// `run` is started again this many times in a row; `retry` starts the count again.
pub const RESTARTS_IN_A_ROW: u32 = 3;

/// The exit code of `run` for an instance or an outpost that was revoked: not restarted (the person enrols again).
const REVOKED: i32 = 4;

/// The folder the mode keeps under the app's data directory.
pub const FOLDER: &str = "runner-only";

#[derive(Debug, Clone, PartialEq, Eq)]
pub enum Refusal {
    /// Windows has no native runner; the mode is not offered there.
    Windows,
    /// The address is not a platform's: not a URL, or with credentials.
    NotAnAddress,
    /// The address is plain http and not on the loopback: a sign-in travels to it.
    PlainHttp,
    /// The organisation is empty, too long, or has characters an organisation's name does not have.
    BadOrganisation,
}

impl Refusal {
    pub fn explain(&self) -> &'static str {
        match self {
            Refusal::Windows => "A runner of your own is not offered on Windows yet: it needs a native process, and Windows has none.",
            Refusal::NotAnAddress => "Give the platform's address as https://<its host>.",
            Refusal::PlainHttp => "That address is plain http, and a sign-in travels to it: give its https address.",
            Refusal::BadOrganisation => "Give the organisation's name as it appears in the platform's address bar or its console.",
        }
    }
}

/// Where the runner goes and for whom. The address is an origin and nothing else: no path, no credentials.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Target {
    pub url: String,
    pub org: String,
}

fn loopback(url: &Url) -> bool {
    match url.host() {
        Some(Host::Domain(name)) => name == "localhost",
        Some(Host::Ipv4(address)) => address.is_loopback(),
        Some(Host::Ipv6(address)) => address.is_loopback(),
        None => false,
    }
}

/// The origin of an address the person gave, when a sign-in may be sent to it.
fn origin_of(address: &str) -> Result<(String, Url), Refusal> {
    let parsed = Url::parse(address.trim()).map_err(|_| Refusal::NotAnAddress)?;
    if !matches!(parsed.scheme(), "http" | "https")
        || parsed.host().is_none()
        || !parsed.username().is_empty()
        || parsed.password().is_some()
    {
        return Err(Refusal::NotAnAddress);
    }
    if parsed.scheme() == "http" && !loopback(&parsed) {
        return Err(Refusal::PlainHttp);
    }
    let origin = parsed.origin().ascii_serialization();
    Ok((origin, parsed))
}

impl Target {
    pub fn parse(url: &str, org: &str) -> Result<Self, Refusal> {
        let (origin, _) = origin_of(url)?;
        let org = org.trim();
        let name_ok = !org.is_empty()
            && org.len() <= 128
            && org.starts_with(|c: char| c.is_ascii_alphanumeric())
            && org.chars().all(|c| c.is_ascii_alphanumeric() || matches!(c, '.' | '_' | '-'));
        if !name_ok {
            // It never starts with `-`: it is an argument of a command, never an option.
            return Err(Refusal::BadOrganisation);
        }
        Ok(Self { url: origin, org: org.to_owned() })
    }
}

/// The codes the person needs: shown natively, and the address to open in the system browser.
#[derive(Debug, Clone, PartialEq, Eq, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Pending {
    pub user_code: String,
    pub verification_uri: String,
    pub verification_uri_complete: String,
    pub expires_in: u64,
    pub fingerprint: String,
}

/// What `personal enrol --json` printed when the instance is active.
#[derive(Debug, Clone, PartialEq, Eq, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Enrolled {
    pub instance_id: String,
    pub organisation: String,
    pub outpost: String,
    pub fingerprint: String,
    pub control_plane: String,
    pub door_keys: Vec<String>,
    pub new_keys: bool,
}

/// One line of `personal enrol --json` (`outpost-personal-enrol.schema.json`; the schema is closed).
#[derive(Debug, Deserialize)]
#[serde(tag = "event", rename_all = "snake_case")]
enum Event {
    Pending(Pending),
    Enrolled(Enrolled),
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub enum Failure {
    /// The sidecar could not be started at all.
    NotStarted(String),
    /// A line of the sidecar is not a document of the schema: the app and the sidecar must be of one release.
    Unreadable(String),
    /// The sidecar ended without the enrolment (the reason it gave, its last line).
    NotEnrolled(String),
    /// The platform named a verification address that is not its own: it is not opened.
    ForeignAddress,
    /// The answer holds a control plane or a key the policy would not take.
    UnusableAnswer(&'static str),
    /// The policy could not be written.
    Policy(String),
}

impl Failure {
    pub fn explain(&self) -> String {
        match self {
            Failure::NotStarted(why) => format!("tranibor-outpost could not be started: {why}"),
            Failure::Unreadable(why) => format!(
                "tranibor-outpost answered something this app cannot read ({why}); the app and its sidecar must be of the same release."
            ),
            Failure::NotEnrolled(said) if said.is_empty() => "The runner was not enrolled.".to_owned(),
            Failure::NotEnrolled(said) => said.clone(),
            Failure::ForeignAddress => {
                "The platform named a sign-in page that is not its own address: nothing was opened and nothing was enrolled.".into()
            }
            Failure::UnusableAnswer(what) => format!("The enrolment's answer holds {what}: the runner was not set up."),
            Failure::Policy(why) => format!("The runner's policy could not be written: {why}"),
        }
    }
}

/// Whether the person's Claude sign-in is on this runner, as `doctor --json` says.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Claude {
    Connected,
    NotConnected,
    /// The check is there and fails (a token that cannot be read): connect again.
    Broken,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Health {
    pub claude: Claude,
    /// Every failed check, as `name: detail`.
    pub problems: Vec<String>,
}

#[derive(Debug, Deserialize)]
#[serde(deny_unknown_fields)]
struct DoctorCheck {
    name: String,
    status: String,
    detail: String,
    #[serde(default)]
    #[allow(dead_code)]
    hint: String,
}

#[derive(Debug, Deserialize)]
#[serde(deny_unknown_fields)]
struct Doctor {
    #[allow(dead_code)]
    ok: bool,
    checks: Vec<DoctorCheck>,
}

/// The check `tranibor-outpost doctor` makes of the Claude sign-in (`doctor.subscription_checks`).
const CLAUDE_CHECK: &str = "subscription anthropic";

pub fn health_of(document: &str) -> Result<Health, Failure> {
    let doctor: Doctor =
        serde_json::from_str(document).map_err(|error| Failure::Unreadable(error.to_string()))?;
    let claude = match doctor
        .checks
        .iter()
        .find(|check| check.name == CLAUDE_CHECK)
        .map(|check| check.status.as_str())
    {
        Some("ok") => Claude::Connected,
        Some("failed") => Claude::Broken,
        _ => Claude::NotConnected,
    };
    let problems = doctor
        .checks
        .iter()
        .filter(|check| check.status == "failed")
        .map(|check| format!("{}: {}", check.name, check.detail))
        .collect();
    Ok(Health { claude, problems })
}

/// What a look at the supervised runner found.
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum Tick {
    /// Nothing is started (before enrolment, or stopped).
    Idle,
    Running,
    /// It had ended and was started again.
    Restarted,
    /// It had ended and could not be started again (why).
    Failed(String),
    /// It ended `RESTARTS_IN_A_ROW` times in a row: waiting for `retry`.
    GaveUp,
    /// The platform revoked this instance or its outpost: it is not started again; enrol again.
    Revoked,
}

pub struct RunnerOnly<S> {
    sidecar: S,
    directory: PathBuf,
    process: Option<Box<dyn Process>>,
    failed_restarts: u32,
    revoked: bool,
    /// The number of the `personal enrol` process while one runs (0 when none): read by [`EnrolHandle`].
    enrolling: Arc<AtomicU32>,
}

/// Ends the enrolment that is in progress from another thread (the app's Quit), while the thread that runs it
/// is still waiting for the person: that thread holds the mode, so this handle does not.
#[derive(Debug, Clone)]
pub struct EnrolHandle(Arc<AtomicU32>);

impl EnrolHandle {
    /// Asks the enrolment's process to end; the enrolment then fails with `NotEnrolled`. Nothing if none runs.
    pub fn stop(&self) {
        let pid = self.0.load(Ordering::SeqCst);
        #[cfg(unix)]
        if pid != 0 {
            let _ = std::process::Command::new("kill").arg("-TERM").arg(pid.to_string()).status();
        }
        #[cfg(not(unix))]
        let _ = pid;
    }
}

/// At most one join at a time, and what the rest of the app asks of it without waiting for it.
#[derive(Debug, Default)]
pub struct JoinGate(AtomicBool);

/// Held for the length of a join; the gate opens again when it is dropped.
#[derive(Debug)]
pub struct Joining(Arc<JoinGate>);

impl JoinGate {
    /// `None` when a join is already in progress: a second click is refused at once.
    pub fn begin(self: &Arc<Self>) -> Option<Joining> {
        (!self.0.swap(true, Ordering::SeqCst)).then(|| Joining(Arc::clone(self)))
    }

    pub fn is_joining(&self) -> bool {
        self.0.load(Ordering::SeqCst)
    }
}

impl Drop for Joining {
    fn drop(&mut self) {
        self.0 .0.store(false, Ordering::SeqCst);
    }
}

/// Where a Claude token goes.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Route {
    /// A join is in progress: the runner's state is being made, nothing is written beside it.
    Wait,
    /// This computer is a hosted runner: the token goes to that runner's own state.
    Runner,
    /// The installation of this computer.
    Local,
}

/// A runner enrolled here owns the token, even before the app has started it; a join in progress owns nothing yet.
pub fn route_claude(joining: bool, enrolled_here: bool) -> Route {
    if joining {
        Route::Wait
    } else if enrolled_here {
        Route::Runner
    } else {
        Route::Local
    }
}

/// `outpost-policy.schema.json` for a hosted runner: the door and its keys as the enrolment answered, no endpoint
/// (a personal runner serves runs, not tools), runs enabled in docker mode. Nothing else is a source.
pub fn policy_document(enrolled: &Enrolled, audit: &str) -> Result<serde_json::Value, Failure> {
    let (origin, parsed) = origin_of(&enrolled.control_plane)
        .map_err(|_| Failure::UnusableAnswer("a control plane that is not a safe address"))?;
    if origin != enrolled.control_plane
        || parsed.path() != "/"
        || parsed.query().is_some()
        || parsed.fragment().is_some()
    {
        return Err(Failure::UnusableAnswer("a control plane that is not an origin"));
    }
    if enrolled.door_keys.is_empty()
        || enrolled.door_keys.len() > 4
        || !enrolled.door_keys.iter().all(|key| door_key(key))
    {
        return Err(Failure::UnusableAnswer("a door key that is not an Ed25519 key"));
    }
    if !audit.starts_with('/') {
        return Err(Failure::Policy("the audit log is not an absolute path".into()));
    }
    Ok(serde_json::json!({
        "control_plane": enrolled.control_plane,
        "door_keys": enrolled.door_keys,
        "endpoints": {},
        "audit": { "file": audit },
        "runs": { "enabled": true, "mode": "docker" },
    }))
}

/// The unpadded base64url of 32 bytes: 43 characters, the last one carrying four bits only.
fn door_key(key: &str) -> bool {
    key.len() == 43
        && key.bytes().all(|b| b.is_ascii_alphanumeric() || b == b'-' || b == b'_')
        && "AEIMQUYcgkosw048".contains(key.chars().last().unwrap_or(' '))
}

impl<S: Sidecar + Launcher> RunnerOnly<S> {
    /// `directory` is the app's own (`<data>/runner-only`). Windows is refused.
    pub fn new(sidecar: S, directory: PathBuf, windows: bool) -> Result<Self, Refusal> {
        if windows {
            return Err(Refusal::Windows);
        }
        Ok(Self {
            sidecar,
            directory,
            process: None,
            failed_restarts: 0,
            revoked: false,
            enrolling: Arc::new(AtomicU32::new(0)),
        })
    }

    pub fn policy_path(&self) -> PathBuf {
        self.directory.join("policy.yaml")
    }

    fn state_dir(&self) -> PathBuf {
        self.directory.join("state")
    }

    fn audit_path(&self) -> PathBuf {
        self.directory.join("audit.jsonl")
    }

    /// The options of `tranibor-outpost` itself: where its policy and its state are. The app's, never the
    /// system's default folders.
    pub fn global(&self) -> Vec<String> {
        vec![
            "--policy".into(),
            self.policy_path().to_string_lossy().into_owned(),
            "--state-dir".into(),
            self.state_dir().to_string_lossy().into_owned(),
        ]
    }

    fn command(&self, words: &[&str]) -> Vec<String> {
        self.global().into_iter().chain(words.iter().map(|word| (*word).to_owned())).collect()
    }

    /// Enrolled once, on this machine: the policy of a finished enrolment is there.
    pub fn is_enrolled(&self) -> bool {
        self.policy_path().is_file()
    }

    /// The device flow. `on_pending` is called once, with the codes, before the wait for the person; its
    /// `verification_uri_complete` has been checked to be on the platform's own origin. Returns the enrolment's
    /// answer, which is what [`Self::write_policy`] takes.
    pub fn enrol(&self, target: &Target, mut on_pending: impl FnMut(&Pending)) -> Result<Enrolled, Failure> {
        let args = self.command(&["personal", "enrol", "--url", &target.url, "--org", &target.org, "--json"]);
        let mut process = self
            .sidecar
            .start(Program::Outpost, &args)
            .map_err(|error| Failure::NotStarted(error.kind().to_string()))?;
        self.enrolling.store(process.id().unwrap_or(0), Ordering::SeqCst);
        let result = read_enrolment(process.as_mut(), target, &mut on_pending);
        self.enrolling.store(0, Ordering::SeqCst);
        result
    }

    pub fn enrol_handle(&self) -> EnrolHandle {
        EnrolHandle(Arc::clone(&self.enrolling))
    }

    /// A new enrolment replaces the one in force: the runner of the old policy is ended first (it keeps the control
    /// plane and keys it loaded, and `start` leaves a running one as it is), then the policy, then `run`.
    pub fn adopt(&mut self, enrolled: &Enrolled) -> Result<(), Failure> {
        self.stop();
        self.failed_restarts = 0;
        self.write_policy(enrolled)?;
        self.start()
    }

    /// The daemon's policy file, from the answer only; then nothing else decides what `run` obeys.
    pub fn write_policy(&self, enrolled: &Enrolled) -> Result<(), Failure> {
        let audit = self.audit_path().to_string_lossy().into_owned();
        let document = policy_document(enrolled, &audit)?;
        let text = format!(
            "# Written by the Tranibor app from the answer of `tranibor-outpost personal enrol`. Do not edit.\n{}\n",
            serde_json::to_string_pretty(&document).expect("a document serialises")
        );
        write_private_directory(&self.directory)
            .and_then(|()| write_private_directory(&self.state_dir()))
            .and_then(|()| replace_file(&self.policy_path(), &text))
            .map_err(|error| Failure::Policy(error.kind().to_string()))
    }

    /// Starts `run` supervised. A runner already started is left as it is.
    pub fn start(&mut self) -> Result<(), Failure> {
        if self.process.is_some() {
            return Ok(());
        }
        self.revoked = false;
        let process = self
            .sidecar
            .start(Program::Outpost, &self.command(&["run"]))
            .map_err(|error| Failure::NotStarted(error.kind().to_string()))?;
        self.process = Some(process);
        Ok(())
    }

    /// One look at the supervised runner; one that ended is started again a bounded number of times in a row.
    pub fn tick(&mut self) -> Tick {
        let Some(process) = self.process.as_mut() else {
            return if self.revoked { Tick::Revoked } else { Tick::Idle };
        };
        let ended = match process.try_wait() {
            Ok(None) => {
                self.failed_restarts = 0;
                return Tick::Running;
            }
            Ok(Some(code)) => code,
            Err(_) => None,
        };
        self.process = None;
        if ended == Some(REVOKED) {
            self.revoked = true;
            return Tick::Revoked;
        }
        if self.failed_restarts >= RESTARTS_IN_A_ROW {
            return Tick::GaveUp;
        }
        self.failed_restarts += 1;
        match self.start() {
            Ok(()) => Tick::Restarted,
            Err(failure) => Tick::Failed(failure.explain()),
        }
    }

    /// The person's gesture after `GaveUp`: the count starts again.
    pub fn retry(&mut self) {
        self.failed_restarts = 0;
    }

    /// On quit: the runner is asked to end. A hosted runner is not left behind: nothing else supervises it.
    pub fn stop(&mut self) {
        if let Some(mut process) = self.process.take() {
            process.stop();
        }
    }

    /// `doctor --json`: what it printed decides, not its exit code (1 on a failed check).
    pub fn health(&self) -> Result<Health, Failure> {
        let done = self
            .sidecar
            .run(Program::Outpost, &self.command(&["doctor", "--json"]), None)
            .map_err(|error| Failure::NotStarted(error.kind().to_string()))?;
        health_of(&done.stdout)
    }

    /// Connect Claude: the token on the runner's standard input and nowhere else, into this runner's state.
    pub fn connect_claude(&self, token: String) -> Result<(), connect_claude::Refusal> {
        connect_claude::connect_with(&self.sidecar, false, &self.global(), token)
    }
}

fn read_enrolment(
    process: &mut dyn Process,
    target: &Target,
    on_pending: &mut impl FnMut(&Pending),
) -> Result<Enrolled, Failure> {
    let mut answer = None;
    while let Some(line) =
        process.read_line().map_err(|error| Failure::NotStarted(error.kind().to_string()))?
    {
        if line.trim().is_empty() {
            continue;
        }
        match serde_json::from_str::<Event>(&line) {
            Ok(Event::Pending(pending)) => {
                if !on_the_platform(&target.url, &pending) {
                    process.stop();
                    return Err(Failure::ForeignAddress);
                }
                on_pending(&pending);
            }
            Ok(Event::Enrolled(enrolled)) => answer = Some(enrolled),
            // Nothing of the line: a line of a sidecar of another release could be anything.
            Err(error) => {
                process.stop();
                return Err(Failure::Unreadable(error.classify_name()));
            }
        }
    }
    let (code, last) = process.wait().map_err(|error| Failure::NotStarted(error.kind().to_string()))?;
    match (code, answer) {
        (Some(0), Some(enrolled)) => Ok(enrolled),
        _ => Err(Failure::NotEnrolled(last)),
    }
}

/// The verification address is the platform's own origin, and the codes name nobody else. A platform that named
/// another host would have the person sign in there: it is not opened.
fn on_the_platform(origin: &str, pending: &Pending) -> bool {
    [&pending.verification_uri, &pending.verification_uri_complete].iter().all(|address| {
        Url::parse(address).map(|parsed| parsed.origin().ascii_serialization() == origin).unwrap_or(false)
    })
}

fn write_private_directory(path: &Path) -> std::io::Result<()> {
    std::fs::create_dir_all(path)?;
    #[cfg(unix)]
    {
        use std::os::unix::fs::PermissionsExt;
        std::fs::set_permissions(path, std::fs::Permissions::from_mode(0o700))?;
    }
    Ok(())
}

/// Written beside, then renamed over: a daemon never reads half a policy.
fn replace_file(path: &Path, text: &str) -> std::io::Result<()> {
    let temporary = path.with_extension("yaml.new");
    std::fs::write(&temporary, text)?;
    std::fs::rename(&temporary, path)
}

trait ClassifyName {
    fn classify_name(&self) -> String;
}

impl ClassifyName for serde_json::Error {
    /// Where it failed and of what kind, never the text of the line.
    fn classify_name(&self) -> String {
        format!("{:?} at column {}", self.classify(), self.column())
    }
}
