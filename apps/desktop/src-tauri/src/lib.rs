//! The desktop surface of Tranibor (ADR 0243 section 6): it supervises a personal installation and its runner.
//!
//! Everything that decides something lives here, with no window library, so the tests run anywhere:
//!
//! - [`supervisor`]: first launch (doctor, init, up, open), the tray's state, the runner restarted;
//! - [`status`]: the one document the app reads, `local-status.schema.json`, through its sidecars only;
//! - [`navigation`]: where the console window may go (the loopback origin, nothing else);
//! - [`deeplink`]: the one link of the `tranibor` scheme that does anything;
//! - [`guard`]: a command answers only to the windows it is for;
//! - [`connect_claude`]: the token goes to the runner's standard input and nowhere else.
//! - [`updater`]: what the updater trusts: a signed manifest, a signed artifact, nothing older than the data, a gesture.
//! - [`runner_only`]: the mode for a hosted deployment, a runner enrolled and supervised with no stack.
//!
//! `main.rs` (feature `app`) only wires these to windows.

pub mod connect_claude;
pub mod deeplink;
pub mod guard;
pub mod navigation;
pub mod runner_only;
pub mod settings;
pub mod sidecar;
pub mod status;
pub mod supervisor;
pub mod updater;
