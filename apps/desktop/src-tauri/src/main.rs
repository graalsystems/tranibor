//! The window shell: a tray, the console window and two native windows with pages the app bundles. Everything that
//! decides something is in the library (`supervisor`, `navigation`, `deeplink`, `connect_claude`); this file wires
//! those to windows. Built with `--features app` (tauri.conf.json).
//!
//! What the windows may do (ADR 0243 sections 7 and 8):
//! - `console` loads the loopback URL of `tranibor local open --print-url`. No capability names it, so it has no IPC.
//!   Navigation goes through `navigation::decide`: its own origin, or the system browser.
//! - `welcome` and `connect-claude` load pages the app bundles and may call the three commands below.
//! - No plugin of the shell, file system, HTTP or process is installed. Sidecars are started from here only.
//! - The updater plugin is registered but no window may call it (no capability names it): the tray's "Check for
//!   updates" item looks through `updater::look` (a manifest whose signature verifies, nothing older than what
//!   migrated the data) and its second click, the person's gesture, installs through `updater::install` (the
//!   installer's own signature is verified before the plugin's `install` sees a byte).
//! - No log plugin: no address, ticket, token or deep link is ever written down.

#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]

use std::path::PathBuf;
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{Arc, Mutex};
use std::time::Duration;

use tauri::menu::{CheckMenuItem, Menu, MenuItem, PredefinedMenuItem};
use tauri::tray::TrayIconBuilder;
use tauri::{AppHandle, Manager, RunEvent, WebviewUrl, WebviewWindow, WebviewWindowBuilder};
use tauri_plugin_deep_link::DeepLinkExt;
use tauri_plugin_updater::UpdaterExt;
use tranibor_desktop::connect_claude::{self, Refusal};
use tranibor_desktop::deeplink;
use tranibor_desktop::guard;
use tranibor_desktop::navigation::{self, Navigation};
use tranibor_desktop::runner_only::{
    self, route_claude, Claude, EnrolHandle, JoinGate, Joining, Route, RunnerOnly, Target, Tick,
};
use tranibor_desktop::settings::Settings;
use tranibor_desktop::sidecar::CommandSidecar;
use tranibor_desktop::supervisor::{stop_on_quit, tray_lines, Failure, Restart, Supervisor};
use tranibor_desktop::updater::{self, Installer, Offer, Source, Verdict};

const CONSOLE: &str = "console";
const WELCOME: &str = "welcome";
const CONNECT_CLAUDE: &str = "connect-claude";
const HOSTED: &str = "hosted";
const POLL: Duration = Duration::from_secs(15);

struct Shell {
    supervisor: Mutex<Supervisor<CommandSidecar>>,
    sidecar: CommandSidecar,
    settings: Mutex<Settings>,
    settings_path: PathBuf,
    items: Items,
    /// What the last look found: the next click on the update item installs it.
    offer: Mutex<Option<Offer>>,
    /// The runner-only mode (a hosted deployment, no stack); `None` on Windows, which has no native runner.
    hosted: Mutex<Option<RunnerOnly<CommandSidecar>>>,
    /// What the hosted window shows, read by its page through `hosted_state`.
    hosted_view: Mutex<HostedView>,
    /// Set once a runner is enrolled here: the app then never starts the `tranibor` sidecar.
    hosted_active: AtomicBool,
    /// The mode exists (it does not on Windows): known without taking the `hosted` lock, which a join holds.
    hosted_available: bool,
    /// At most one join at a time; read by the loop, Quit and the Claude token without waiting for the join.
    gate: Arc<JoinGate>,
    /// Ends the enrolment in progress from Quit, without the `hosted` lock.
    enrol_handle: Option<EnrolHandle>,
}

/// What the native hosted window shows: the codes of the device flow, the fingerprint to compare, and where it is.
#[derive(Debug, Clone, Default, serde::Serialize)]
struct HostedView {
    phase: String,
    user_code: String,
    address: String,
    fingerprint: String,
    message: String,
    claude: String,
}

struct Items {
    stack: MenuItem<tauri::Wry>,
    runner: MenuItem<tauri::Wry>,
    relay: MenuItem<tauri::Wry>,
    problem: MenuItem<tauri::Wry>,
    update: MenuItem<tauri::Wry>,
}

fn windows() -> bool {
    cfg!(windows)
}

fn show_problem(shell: &Shell, text: &str) {
    let _ = shell.items.problem.set_text(text);
    let _ = shell.items.problem.set_enabled(false);
}

fn show_status(shell: &Shell, status: &tranibor_desktop::status::LocalStatus) {
    let [stack, runner, relay] = tray_lines(status);
    let _ = shell.items.stack.set_text(stack);
    let _ = shell.items.runner.set_text(runner);
    let _ = shell.items.relay.set_text(relay);
}

/// Opens the console on the single-use URL `open --print-url` printed; the URL is used once and dropped.
/// A console window that is already there is destroyed first and waited for: a label is free again only once the
/// window is gone, and the ticket is already spent, so a failed build is shown rather than dropped.
fn open_console(app: &AppHandle, url: String) {
    if let Some(window) = app.get_webview_window(CONSOLE) {
        let _ = window.destroy();
        for _ in 0..50 {
            if app.get_webview_window(CONSOLE).is_none() {
                break;
            }
            std::thread::sleep(Duration::from_millis(100));
        }
    }
    let built = build_console(app, &url);
    drop(url);
    if built.is_err() {
        // Nothing of the URL or of the error text: the error could repeat the address.
        let shell = app.state::<Arc<Shell>>();
        show_problem(&shell, "The console window could not be opened. Choose Open the console again.");
    }
}

fn build_console(app: &AppHandle, url: &str) -> Result<(), ()> {
    let origin = navigation::console_origin(url).ok_or(())?;
    let external = url.parse().map_err(|_| ())?;
    WebviewWindowBuilder::new(app, CONSOLE, WebviewUrl::External(external))
        .title("Tranibor")
        .inner_size(1280.0, 860.0)
        .on_navigation(move |target| match navigation::decide(&origin, target.as_str()) {
            Navigation::Allow => true,
            Navigation::OpenInBrowser => {
                open_in_browser(target.as_str());
                false
            }
            Navigation::Refuse => false,
        })
        .build()
        .map(|_| ())
        .map_err(|_| ())
}

/// The system browser, for an `http(s)` address `navigation::decide` already sorted out. No shell string is built.
fn open_in_browser(url: &str) {
    #[cfg(target_os = "macos")]
    let started = std::process::Command::new("open").arg(url).spawn();
    #[cfg(target_os = "windows")]
    let started = std::process::Command::new("rundll32").arg("url.dll,FileProtocolHandler").arg(url).spawn();
    #[cfg(all(unix, not(target_os = "macos")))]
    let started = std::process::Command::new("xdg-open").arg(url).spawn();
    let _ = started;
}

fn show_own_window(app: &AppHandle, label: &str, page: &str, title: &str, size: (f64, f64)) {
    if let Some(window) = app.get_webview_window(label) {
        let _ = window.set_focus();
        return;
    }
    let _ = WebviewWindowBuilder::new(app, label, WebviewUrl::App(page.into()))
        .title(title)
        .inner_size(size.0, size.1)
        .resizable(false)
        .build();
}

fn show_connect_claude(app: &AppHandle) {
    show_own_window(app, CONNECT_CLAUDE, "connect-claude.html", "Connect Claude", (520.0, 480.0));
}

fn show_welcome(app: &AppHandle) {
    show_own_window(app, WELCOME, "welcome.html", "Welcome to Tranibor", (520.0, 420.0));
}

/// First launch, or the person's retry. Runs on its own thread: `up` takes minutes.
fn launch(app: AppHandle, email: Option<String>) {
    std::thread::spawn(move || {
        let shell = app.state::<Arc<Shell>>();
        let result = {
            let mut supervisor = shell.supervisor.lock().expect("supervisor");
            supervisor.retry();
            supervisor.first_launch(email.as_deref())
        };
        match result {
            Ok(launch) => {
                show_status(&shell, &launch.status);
                let _ = shell.items.problem.set_text("");
                open_console(&app, launch.console_url);
            }
            Err(Failure::NeedsOwnerEmail) => show_welcome(&app),
            Err(failure) => show_problem(&shell, &failure.explain()),
        }
    });
}

/// The tray's look at the installation; `tick` runs `up` again when the runner is down.
fn watch(app: AppHandle) {
    std::thread::spawn(move || loop {
        std::thread::sleep(POLL);
        let shell = app.state::<Arc<Shell>>();
        if shell.gate.is_joining() {
            // A join is in progress (the mode is locked by it): neither the local stack nor the runner is touched.
            continue;
        }
        if shell.hosted_active.load(Ordering::SeqCst) {
            // The runner-only mode: the runner is looked at; `tranibor` is never started.
            let tick = shell.hosted.lock().expect("hosted").as_mut().map(|mode| mode.tick());
            match tick {
                Some(Tick::GaveUp) => show_problem(&shell, "The runner does not start. Choose Retry."),
                Some(Tick::Failed(reason)) => show_problem(&shell, &reason),
                Some(Tick::Revoked) => {
                    show_problem(&shell, "The platform revoked this runner: join the deployment again.")
                }
                _ => {}
            }
            refresh_hosted(&shell);
            continue;
        }
        let tick = shell.supervisor.lock().expect("supervisor").tick();
        match tick {
            Ok(tick) => {
                show_status(&shell, &tick.status);
                match tick.restart {
                    Some(Restart::Failed(reason)) => show_problem(&shell, &reason),
                    Some(Restart::GaveUp) => show_problem(
                        &shell,
                        "The runner does not start. See `tranibor local logs`, then Retry.",
                    ),
                    _ => {}
                }
            }
            Err(failure) => show_problem(&shell, &failure.explain()),
        }
    });
}

fn set_view(shell: &Shell, view: HostedView) {
    *shell.hosted_view.lock().expect("view") = view;
}

fn claude_words(claude: Claude) -> &'static str {
    match claude {
        Claude::Connected => "connected",
        Claude::NotConnected => "not connected",
        Claude::Broken => "needs attention",
    }
}

/// `doctor --json`: whether Claude is connected, shown in the hosted window and the tray.
fn refresh_hosted(shell: &Shell) {
    let health = match shell.hosted.lock().expect("hosted").as_ref() {
        Some(mode) => mode.health(),
        None => return,
    };
    let mut view = shell.hosted_view.lock().expect("view");
    match health {
        Ok(health) => {
            view.claude = claude_words(health.claude).to_owned();
            let _ = shell.items.relay.set_text(format!("Claude: {}", view.claude));
            if let Some(problem) = health.problems.first() {
                let _ = shell.items.problem.set_text(problem);
            }
        }
        Err(failure) => view.message = failure.explain(),
    }
}

/// The device flow, then the policy, then `run`. Runs on its own thread: the person takes minutes to approve.
fn join(app: AppHandle, target: Target, _joining: Joining) {
    let shell = app.state::<Arc<Shell>>();
    let mut guard = shell.hosted.lock().expect("hosted");
    let Some(mode) = guard.as_mut() else { return };
    set_view(
        &shell,
        HostedView {
            phase: "waiting".into(),
            message: "Contacting the platform...".into(),
            ..Default::default()
        },
    );
    let enrolled = mode.enrol(&target, |pending| {
        set_view(
            &shell,
            HostedView {
                phase: "waiting".into(),
                user_code: pending.user_code.clone(),
                address: pending.verification_uri_complete.clone(),
                fingerprint: pending.fingerprint.clone(),
                ..Default::default()
            },
        );
        // Checked to be the platform's own origin by `runner_only`; the person signs in afresh there.
        open_in_browser(&pending.verification_uri_complete);
    });
    // A runner already running is ended first: it keeps the control plane and the keys it loaded.
    let started = enrolled.and_then(|enrolled| mode.adopt(&enrolled));
    drop(guard);
    match started {
        Ok(()) => {
            shell.hosted_active.store(true, Ordering::SeqCst);
            set_view(&shell, HostedView { phase: "running".into(), ..Default::default() });
            let _ = shell.items.runner.set_text("Runner: running");
            refresh_hosted(&shell);
        }
        Err(failure) => set_view(
            &shell,
            HostedView { phase: "failed".into(), message: failure.explain(), ..Default::default() },
        ),
    }
}

fn show_hosted(app: &AppHandle) {
    show_own_window(app, HOSTED, "hosted.html", "Join a hosted deployment", (520.0, 520.0));
}

#[tauri::command]
fn join_hosted(window: WebviewWindow, url: String, org: String) -> Result<(), String> {
    own_window(&window, HOSTED)?;
    let target = Target::parse(&url, &org).map_err(|refusal| refusal.explain().to_owned())?;
    let app = window.app_handle().clone();
    let shell = app.state::<Arc<Shell>>();
    if !shell.hosted_available {
        return Err(runner_only::Refusal::Windows.explain().to_owned());
    }
    let Some(joining) = shell.gate.begin() else {
        return Err("A join is already in progress: finish it in the hosted window first.".to_owned());
    };
    drop(shell);
    std::thread::spawn(move || join(app, target, joining));
    Ok(())
}

#[tauri::command]
fn hosted_state(window: WebviewWindow) -> Result<HostedView, String> {
    own_window(&window, HOSTED)?;
    Ok(window.app_handle().state::<Arc<Shell>>().hosted_view.lock().expect("view").clone())
}

fn own_window(window: &WebviewWindow, label: &str) -> Result<(), String> {
    guard::own_window(window.label(), label)
}

#[tauri::command]
fn submit_owner_email(window: WebviewWindow, email: String) -> Result<(), String> {
    own_window(&window, WELCOME)?;
    let address = email.trim();
    if address.is_empty()
        || address.len() > 254
        || address.contains(char::is_whitespace)
        || !address.contains('@')
    {
        return Err("Enter an e-mail address.".into());
    }
    launch(window.app_handle().clone(), Some(address.to_owned()));
    Ok(())
}

#[tauri::command]
fn submit_claude_token(window: WebviewWindow, token: String) -> Result<(), String> {
    own_window(&window, CONNECT_CLAUDE)?;
    let shell = window.app_handle().state::<Arc<Shell>>();
    // A hosted runner keeps its sign-in in its own state; the token goes to that runner's standard input.
    // A runner enrolled here owns the token even before the app started it: it goes to that runner's own state,
    // never to the default one. While a join is in progress nothing is written.
    let enrolled_here = shell.hosted_active.load(Ordering::SeqCst)
        || match shell.hosted.try_lock() {
            Ok(guard) => guard.as_ref().is_some_and(|mode| mode.is_enrolled()),
            Err(_) => false,
        };
    let on_runner = matches!(route_claude(shell.gate.is_joining(), enrolled_here), Route::Runner);
    if matches!(route_claude(shell.gate.is_joining(), enrolled_here), Route::Wait) {
        return Err("Wait until joining the deployment is finished, then connect Claude.".to_owned());
    }
    let connected = if on_runner {
        let guard = shell.hosted.lock().expect("hosted");
        match guard.as_ref() {
            Some(mode) => mode.connect_claude(token),
            None => Err(Refusal::NotStarted("no runner".into())),
        }
    } else {
        connect_claude::connect(&shell.sidecar, windows(), token)
    };
    if connected.is_ok() && on_runner {
        refresh_hosted(&shell);
    }
    connected.map_err(|refusal| match refusal {
        Refusal::Empty => "Paste the token first.".to_owned(),
        Refusal::NotStarted(_) => "The runner could not be started.".to_owned(),
        Refusal::NotKept(said) if said.is_empty() => "Nothing was kept.".to_owned(),
        Refusal::NotKept(said) => said,
    })
}

#[tauri::command]
fn close_window(window: WebviewWindow) -> Result<(), String> {
    guard::one_of_own_windows(window.label(), &[WELCOME, CONNECT_CLAUDE, HOSTED])?;
    window.close().map_err(|error| error.to_string())
}

const CHECK_FOR_UPDATES: &str = "Check for updates...";

/// The manifest and its signature, over https only.
struct Web;

impl Source for Web {
    fn get(&self, url: &str) -> Result<Vec<u8>, String> {
        let client = reqwest::blocking::Client::builder()
            .https_only(true)
            .timeout(Duration::from_secs(30))
            .build()
            .map_err(|error| error.to_string())?;
        let answer =
            client.get(url).send().and_then(|answer| answer.error_for_status()).map_err(|e| e.to_string())?;
        answer.bytes().map(|bytes| bytes.to_vec()).map_err(|error| error.to_string())
    }
}

/// The plugin's download and install, reached only after `updater::install` approved the offer. What the plugin
/// itself found must be the offer that was verified, or nothing is fetched.
struct Plugin {
    app: AppHandle,
    found: Mutex<Option<tauri_plugin_updater::Update>>,
}

impl Installer for Plugin {
    fn download(&self, offer: &Offer) -> Result<Vec<u8>, String> {
        let updater = self.app.updater().map_err(|error| error.to_string())?;
        let update = tauri::async_runtime::block_on(updater.check())
            .map_err(|error| error.to_string())?
            .ok_or("the update is no longer offered")?;
        let found = updater::Found {
            version: &update.version,
            signature: &update.signature,
            url: update.download_url.as_str(),
        };
        if !updater::is_the_verified_offer(offer, &found) {
            return Err("the plugin was offered something other than the verified manifest".into());
        }
        let bytes = tauri::async_runtime::block_on(update.download(|_, _| {}, || {}))
            .map_err(|error| error.to_string())?;
        *self.found.lock().expect("update") = Some(update);
        Ok(bytes)
    }

    fn install(&self, installer: Vec<u8>) -> Result<(), String> {
        let update = self.found.lock().expect("update").take().ok_or("nothing was downloaded")?;
        update.install(installer).map_err(|error| error.to_string())
    }
}

fn updater_settings(app: &AppHandle) -> Option<(String, String)> {
    let config = app.config().plugins.0.get("updater")?;
    let key = config.get("pubkey")?.as_str()?.to_owned();
    let endpoint = config.get("endpoints")?.as_array()?.first()?.as_str()?.to_owned();
    Some((key, endpoint))
}

fn platform() -> String {
    let os = if cfg!(target_os = "macos") { "darwin" } else { std::env::consts::OS };
    format!("{os}-{}", std::env::consts::ARCH)
}

/// The tray's update item. First click: look. When something verified is on offer, the next click is the yes.
fn update_clicked(app: AppHandle) {
    std::thread::spawn(move || {
        let shell = app.state::<Arc<Shell>>();
        let say = |text: &str| show_problem(&shell, text);
        let Some((key, endpoint)) = updater_settings(&app) else {
            return say("This build has no updater settings.");
        };
        let Some(directory) =
            updater::default_data_directory(&|name| std::env::var(name).ok(), std::env::consts::OS)
        else {
            return say("The data directory is unknown: no update is offered.");
        };
        let offered = shell.offer.lock().expect("offer").clone();
        if let Some(offer) = offered {
            let _ = shell.items.update.set_enabled(false);
            let plugin = Plugin { app: app.clone(), found: Mutex::new(None) };
            match updater::install(&plugin, &offer, true, &key) {
                Ok(()) => app.restart(),
                Err(failure) => {
                    *shell.offer.lock().expect("offer") = None;
                    let _ = shell.items.update.set_text(CHECK_FOR_UPDATES);
                    let _ = shell.items.update.set_enabled(true);
                    say(&format!("The update was not installed: {failure:?}"));
                }
            }
            return;
        }
        let installed = app.package_info().version.to_string();
        match updater::look(&Web, &endpoint, &key, &installed, &platform(), &directory) {
            Ok(Verdict::Available(offer)) => {
                let _ =
                    shell.items.update.set_text(format!("Install Tranibor {} and restart", offer.version));
                *shell.offer.lock().expect("offer") = Some(offer);
                let _ = shell.items.problem.set_text("");
            }
            Ok(Verdict::UpToDate) => say("Tranibor is up to date."),
            Err(failure) => say(&format!("No update: {failure:?}")),
        }
    });
}

/// On its own thread and without the supervisor's lock: a first launch (or a runner restart) holds that lock for the
/// whole of `up`, and the tray's menu thread must not wait for it. `down` may then run beside a running `up`; `up`
/// fails and is shown or the app is already gone.
fn quit(app: &AppHandle) {
    let handle = app.clone();
    std::thread::spawn(move || {
        let shell = handle.state::<Arc<Shell>>();
        if let Some(enrolling) = shell.enrol_handle.as_ref().filter(|_| shell.gate.is_joining()) {
            // The device flow is waiting for the person: its sidecar ends with the app, not minutes later.
            enrolling.stop();
        }
        if shell.hosted_active.load(Ordering::SeqCst) {
            // No stack here: the runner is the only thing the app started, and it ends with the app.
            if let Some(mode) = shell.hosted.lock().expect("hosted").as_mut() {
                mode.stop();
            }
            handle.exit(0);
            return;
        }
        let stop = shell.settings.lock().expect("settings").stop_stack_on_quit;
        if let Err(failure) = stop_on_quit(&shell.sidecar, None, stop) {
            show_problem(&shell, &failure.explain());
        }
        handle.exit(0);
    });
}

fn main() {
    let sidecar = CommandSidecar::beside_the_executable().expect("the sidecars sit beside the executable");
    let runner_binary = (!windows()).then(|| sidecar.outpost.clone());
    tauri::Builder::default()
        // First, so that a second launch (the link of the system) reaches the running app and its deep-link plugin.
        .plugin(tauri_plugin_single_instance::init(|_app, _arguments, _directory| {}))
        .plugin(tauri_plugin_deep_link::init())
        .plugin(tauri_plugin_updater::Builder::new().build())
        .invoke_handler(tauri::generate_handler![
            submit_owner_email,
            submit_claude_token,
            close_window,
            join_hosted,
            hosted_state
        ])
        .setup(move |app| {
            let settings_path = app.path().app_data_dir()?.join("settings.json");
            let settings = Settings::load(&settings_path);
            let handle = app.handle().clone();

            let item = |text: &str| MenuItem::new(&handle, text, false, None::<&str>);
            let items = Items {
                stack: item("Stack: ...")?,
                runner: item("Runner: ...")?,
                relay: item("Relay: ...")?,
                problem: item("")?,
                update: MenuItem::with_id(&handle, "update", CHECK_FOR_UPDATES, true, None::<&str>)?,
            };
            let open = MenuItem::with_id(&handle, "open", "Open the console", true, None::<&str>)?;
            let join =
                MenuItem::with_id(&handle, "join", "Join a hosted deployment...", !windows(), None::<&str>)?;
            let connect = MenuItem::with_id(&handle, "connect", "Connect Claude...", true, None::<&str>)?;
            let retry = MenuItem::with_id(&handle, "retry", "Retry", true, None::<&str>)?;
            let stop = CheckMenuItem::with_id(
                &handle,
                "stop",
                "Stop Tranibor when I quit",
                true,
                settings.stop_stack_on_quit,
                None::<&str>,
            )?;
            let leave = MenuItem::with_id(&handle, "quit", "Quit", true, None::<&str>)?;
            let line = PredefinedMenuItem::separator(&handle)?;
            let menu = Menu::with_items(
                &handle,
                &[
                    &items.stack,
                    &items.runner,
                    &items.relay,
                    &items.problem,
                    &line,
                    &open,
                    &join,
                    &connect,
                    &retry,
                    &items.update,
                    &stop,
                    &leave,
                ],
            )?;

            // The runner-only mode keeps its own folder under the app's data directory; it is refused on Windows.
            let hosted = RunnerOnly::new(
                sidecar.clone(),
                app.path().app_data_dir()?.join(runner_only::FOLDER),
                windows(),
            )
            .ok();
            let enrol_handle = hosted.as_ref().map(|mode| mode.enrol_handle());
            let hosted_available = hosted.is_some();
            let enrolled_here = hosted.as_ref().is_some_and(|mode| mode.is_enrolled());
            app.manage(Arc::new(Shell {
                supervisor: Mutex::new(Supervisor::new(
                    sidecar.clone(),
                    windows(),
                    None,
                    runner_binary.clone(),
                )),
                sidecar: sidecar.clone(),
                settings: Mutex::new(settings),
                settings_path,
                items,
                offer: Mutex::new(None),
                hosted: Mutex::new(hosted),
                hosted_view: Mutex::new(HostedView::default()),
                hosted_active: AtomicBool::new(enrolled_here),
                hosted_available,
                gate: Arc::new(JoinGate::default()),
                enrol_handle,
            }));

            let stop_item = stop.clone();
            TrayIconBuilder::new()
                .icon(app.default_window_icon().expect("the app's icon").clone())
                .tooltip("Tranibor")
                .menu(&menu)
                .on_menu_event(move |app, event| match event.id().as_ref() {
                    "open" => {
                        let handle = app.clone();
                        std::thread::spawn(move || {
                            let shell = handle.state::<Arc<Shell>>();
                            let opened = shell.supervisor.lock().expect("supervisor").open();
                            match opened {
                                Ok(launch) => open_console(&handle, launch.console_url),
                                Err(failure) => show_problem(&shell, &failure.explain()),
                            }
                        });
                    }
                    "connect" => show_connect_claude(app),
                    "update" => update_clicked(app.clone()),
                    "join" => show_hosted(app),
                    "retry" => {
                        let shell = app.state::<Arc<Shell>>();
                        if shell.hosted_active.load(Ordering::SeqCst) {
                            // Never waits for a join that holds the mode: the tray's thread is the interface's.
                            if let Ok(mut guard) = shell.hosted.try_lock() {
                                if let Some(mode) = guard.as_mut() {
                                    mode.retry();
                                    let _ = mode.start();
                                }
                            }
                        } else {
                            launch(app.clone(), None);
                        }
                    }
                    "stop" => {
                        let shell = app.state::<Arc<Shell>>();
                        let mut settings = shell.settings.lock().expect("settings");
                        settings.stop_stack_on_quit = stop_item.is_checked().unwrap_or(false);
                        let _ = settings.save(&shell.settings_path);
                    }
                    "quit" => quit(app),
                    _ => {}
                })
                .build(app)?;

            // The only link that does anything: exactly `tranibor://connect-claude`. Nothing else is looked at,
            // stored or written down.
            let linked = app.handle().clone();
            let on_link = linked.clone();
            app.deep_link().on_open_url(move |event| {
                if deeplink::asks_for_connect_claude(event.urls().iter().map(|url| url.as_str())) {
                    show_connect_claude(&on_link);
                }
            });
            // A link that started the app (Linux and Windows pass it in argv): the plugin read it and emitted its
            // event during its own setup, before the listener above existed. Ask for it.
            if let Ok(Some(urls)) = app.deep_link().get_current() {
                if deeplink::asks_for_connect_claude(urls.iter().map(|url| url.as_str())) {
                    show_connect_claude(&linked);
                }
            }
            #[cfg(any(target_os = "linux", all(debug_assertions, windows)))]
            {
                let _ = app.deep_link().register_all();
            }

            // A runner enrolled here is resumed with no stack; otherwise the local installation starts as before.
            if enrolled_here {
                let shell = handle.state::<Arc<Shell>>();
                let started = shell.hosted.lock().expect("hosted").as_mut().map(|mode| mode.start());
                if let Some(Err(failure)) = started {
                    show_problem(&shell, &failure.explain());
                }
                set_view(&shell, HostedView { phase: "running".into(), ..Default::default() });
                let _ = shell.items.runner.set_text("Runner: running");
            } else {
                launch(handle.clone(), None);
            }
            watch(handle);
            Ok(())
        })
        .build(tauri::generate_context!())
        .expect("the app could not be built")
        .run(|_app, event| {
            // Closing the last window leaves the tray: the app quits from its menu only.
            if let RunEvent::ExitRequested { api, code, .. } = event {
                if code.is_none() {
                    api.prevent_exit();
                }
            }
        });
}
